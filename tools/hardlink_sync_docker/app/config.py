from ._utils import load_impl
_impl = load_impl('config.py', 'hardlink_sync_impl_config')

SyncConfig = _impl.SyncConfig
RuntimeState = _impl.RuntimeState
get_config_dir = _impl.get_config_dir
get_log_dir = _impl.get_log_dir
tail_log = _impl.tail_log
cleanup_old_logs = _impl.cleanup_old_logs
