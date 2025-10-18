import os
import tempfile
from pathlib import Path

from tools.hardlink_sync_docker.app.config import SyncConfig


def test_config_validation_paths_and_values():
    with tempfile.TemporaryDirectory() as tmp:
        src1 = Path(tmp) / "src1"
        src2 = Path(tmp) / "src2"
        dest = Path(tmp) / "dest"
        src1.mkdir()
        src2.mkdir()
        dest.mkdir()

        # Good config
        cfg = SyncConfig(
            sources=[str(src1), str(src2)],
            destination=str(dest),
            method="hardlink",
            cross_device=False,
            delay_seconds=0,
            exclude_patterns=["*.tmp"],
            schedule_interval_minutes=5,
            log_retention_days=2,
        )
        cfg.validate()  # should not raise

        # Bad method
        bad = SyncConfig(sources=[str(src1)], destination=str(dest), method="bad")
        try:
            bad.validate()
            assert False, "expected validation error"
        except ValueError:
            pass

        # Missing source
        miss = SyncConfig(sources=[], destination=str(dest))
        try:
            miss.validate()
            assert False, "expected validation error"
        except ValueError:
            pass

        # Non-existent path
        nx = SyncConfig(sources=[str(src1), str(dest / 'nope')], destination=str(dest))
        try:
            nx.validate()
            assert False, "expected validation error"
        except ValueError:
            pass


def test_config_save_and_load(tmp_path):
    cfg_dir = tmp_path / "cfg"
    os.environ["CONFIG_DIR"] = str(cfg_dir)

    src = tmp_path / "s"
    d = tmp_path / "d"
    src.mkdir()
    d.mkdir()

    cfg = SyncConfig(sources=[str(src)], destination=str(d))
    cfg.validate()
    cfg.save()

    loaded = SyncConfig.load(str(cfg_dir))
    assert loaded.destination == str(d)
    assert loaded.sources == [str(src)]
