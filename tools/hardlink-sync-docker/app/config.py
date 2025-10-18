import json
import os
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple


DEFAULT_CONFIG_DIR = os.environ.get("CONFIG_DIR", "/data/config")
DEFAULT_LOG_DIR = os.environ.get("LOG_DIR", "/data/logs/hardlink-sync")


def ensure_dir(p: str) -> None:
    Path(p).mkdir(parents=True, exist_ok=True)


@dataclass
class SyncConfig:
    sources: List[str] = field(default_factory=list)
    destination: str = ""
    method: str = "hardlink"  # 'hardlink' or 'copy'
    cross_device: bool = False
    delay_seconds: int = 0
    exclude_patterns: List[str] = field(default_factory=list)
    schedule_interval_minutes: int = 60
    log_retention_days: int = 7

    def validate(self) -> None:
        if not isinstance(self.sources, list) or not all(isinstance(s, str) for s in self.sources):
            raise ValueError("sources must be a list of strings")
        if len(self.sources) == 0:
            raise ValueError("at least one source path is required")
        if not isinstance(self.destination, str) or not self.destination:
            raise ValueError("destination path is required")
        if self.method not in ("hardlink", "copy"):
            raise ValueError("method must be 'hardlink' or 'copy'")
        if self.delay_seconds < 0:
            raise ValueError("delay_seconds must be >= 0")
        if self.schedule_interval_minutes <= 0:
            raise ValueError("schedule_interval_minutes must be > 0")
        if self.log_retention_days < 0:
            raise ValueError("log_retention_days must be >= 0")

        # Path validations
        all_paths = set(self.sources + [self.destination])
        for p in all_paths:
            if not os.path.exists(p):
                raise ValueError(f"path does not exist: {p}")
            if not os.path.isdir(p):
                raise ValueError(f"path is not a directory: {p}")

        # If cross_device is False, ensure destination and all sources are on the same filesystem
        if not self.cross_device:
            try:
                dest_dev = os.stat(self.destination).st_dev
                for s in self.sources:
                    if os.stat(s).st_dev != dest_dev:
                        raise ValueError("All paths must be on the same filesystem when cross_device is False")
            except FileNotFoundError as e:
                raise ValueError(str(e))

    @classmethod
    def load(cls, config_dir: str = DEFAULT_CONFIG_DIR) -> "SyncConfig":
        ensure_dir(config_dir)
        config_path = os.path.join(config_dir, "config.json")
        if not os.path.exists(config_path):
            # create default config
            cfg = cls()
            cfg.save(config_dir)
            return cfg
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Backwards/forwards compatibility handling
        return cls(
            sources=data.get("sources", []),
            destination=data.get("destination", ""),
            method=data.get("method", "hardlink"),
            cross_device=bool(data.get("cross_device", False)),
            delay_seconds=int(data.get("delay_seconds", 0)),
            exclude_patterns=list(data.get("exclude_patterns", [])),
            schedule_interval_minutes=int(data.get("schedule_interval_minutes", 60)),
            log_retention_days=int(data.get("log_retention_days", 7)),
        )

    def save(self, config_dir: str = DEFAULT_CONFIG_DIR) -> None:
        ensure_dir(config_dir)
        config_path = os.path.join(config_dir, "config.json")
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2, ensure_ascii=False)


class RuntimeState:
    def __init__(self, log_dir: str = DEFAULT_LOG_DIR) -> None:
        self._lock = threading.Lock()
        self.running: bool = False
        self.last_run_start: Optional[str] = None
        self.last_run_end: Optional[str] = None
        self.last_return_code: Optional[int] = None
        self.last_log_file: Optional[str] = None
        self.log_dir = log_dir
        ensure_dir(log_dir)

    def to_dict(self) -> dict:
        return {
            "running": self.running,
            "last_run_start": self.last_run_start,
            "last_run_end": self.last_run_end,
            "last_return_code": self.last_return_code,
            "last_log_file": self.last_log_file,
        }

    def start_run(self, log_file: str) -> bool:
        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            return False
        self.running = True
        self.last_run_start = datetime.utcnow().isoformat() + "Z"
        self.last_log_file = log_file
        return True

    def end_run(self, return_code: int) -> None:
        self.last_run_end = datetime.utcnow().isoformat() + "Z"
        self.last_return_code = return_code
        self.running = False
        try:
            self._lock.release()
        except RuntimeError:
            pass


def get_config_dir() -> str:
    return DEFAULT_CONFIG_DIR


def get_log_dir() -> str:
    ensure_dir(DEFAULT_LOG_DIR)
    return DEFAULT_LOG_DIR


def tail_log(log_file: str, max_lines: int = 200) -> List[str]:
    if not log_file or not os.path.exists(log_file):
        return []
    lines: List[str] = []
    with open(log_file, "r", encoding="utf-8", errors="ignore") as f:
        for line in f.readlines()[-max_lines:]:
            lines.append(line.rstrip("\n"))
    return lines


def cleanup_old_logs(log_dir: str, retention_days: int) -> List[str]:
    removed: List[str] = []
    if retention_days <= 0:
        return removed
    now = datetime.utcnow().timestamp()
    max_age = retention_days * 86400
    for entry in Path(log_dir).glob("*.log"):
        try:
            if now - entry.stat().st_mtime > max_age:
                entry.unlink()
                removed.append(str(entry))
        except FileNotFoundError:
            continue
    return removed
