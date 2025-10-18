import os
import threading
import time
from datetime import datetime, timedelta
from typing import Callable, Optional


class BaseScheduler:
    def start(self) -> None:
        raise NotImplementedError

    def shutdown(self) -> None:
        raise NotImplementedError

    def update_interval_minutes(self, minutes: int) -> None:
        raise NotImplementedError

    def trigger_now(self) -> None:
        raise NotImplementedError

    def next_run_time(self) -> Optional[datetime]:
        raise NotImplementedError


class FallbackIntervalScheduler(BaseScheduler):
    def __init__(self, interval_minutes: int, job_func: Callable[[], None]):
        self.interval_minutes = max(1, int(interval_minutes))
        self.job_func = job_func
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._next: Optional[datetime] = None

    def _runner(self) -> None:
        while not self._stop.is_set():
            self._next = datetime.utcnow() + timedelta(minutes=self.interval_minutes)
            # Sleep in small intervals to allow quick shutdown
            remaining = self.interval_minutes * 60
            while remaining > 0 and not self._stop.is_set():
                step = min(1.0, remaining)
                time.sleep(step)
                remaining -= step
            if self._stop.is_set():
                break
            try:
                self.job_func()
            except Exception:
                # best-effort; real logging handled by job
                pass

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._runner, name="hl-sync-scheduler", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def update_interval_minutes(self, minutes: int) -> None:
        self.interval_minutes = max(1, int(minutes))

    def trigger_now(self) -> None:
        # Run job in a separate thread to avoid blocking scheduler
        t = threading.Thread(target=self.job_func, name="hl-sync-manual", daemon=True)
        t.start()

    def next_run_time(self) -> Optional[datetime]:
        return self._next


class APSchedulerWrapper(BaseScheduler):
    def __init__(self, interval_minutes: int, job_func: Callable[[], None]):
        # Lazy import to avoid hard dependency
        from apscheduler.schedulers.background import BackgroundScheduler

        self._scheduler = BackgroundScheduler()
        self.job_func = job_func
        self.interval_minutes = max(1, int(interval_minutes))
        self._job = None

    def start(self) -> None:
        if not self._scheduler.running:
            self._scheduler.start()
        self._schedule_job()

    def _schedule_job(self) -> None:
        if self._job is not None:
            try:
                self._scheduler.remove_job(self._job.id)
            except Exception:
                pass
        self._job = self._scheduler.add_job(self.job_func, "interval", minutes=self.interval_minutes, id="hardlink-sync-job", replace_existing=True)

    def shutdown(self) -> None:
        try:
            self._scheduler.shutdown(wait=False)
        except Exception:
            pass

    def update_interval_minutes(self, minutes: int) -> None:
        self.interval_minutes = max(1, int(minutes))
        self._schedule_job()

    def trigger_now(self) -> None:
        try:
            self.job_func()
        except Exception:
            pass

    def next_run_time(self) -> Optional[datetime]:
        if self._job is None:
            return None
        return getattr(self._job, 'next_run_time', None)


def create_scheduler(interval_minutes: int, job_func: Callable[[], None]) -> BaseScheduler:
    try:
        # Attempt to import APScheduler
        import apscheduler  # noqa: F401
        return APSchedulerWrapper(interval_minutes, job_func)
    except Exception:
        return FallbackIntervalScheduler(interval_minutes, job_func)
