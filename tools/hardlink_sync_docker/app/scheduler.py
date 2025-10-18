from ._utils import load_impl
_impl = load_impl('scheduler.py', 'hardlink_sync_impl_scheduler')

BaseScheduler = _impl.BaseScheduler
FallbackIntervalScheduler = _impl.FallbackIntervalScheduler
APSchedulerWrapper = _impl.APSchedulerWrapper
create_scheduler = _impl.create_scheduler
