from ._utils import load_impl
_impl = load_impl('main.py', 'hardlink_sync_impl_main')

# Re-export public API
AppState = _impl.AppState
STATE = _impl.STATE
choose_port = _impl.choose_port
run_sync = _impl.run_sync
Handler = _impl.Handler
start_http_server = _impl.start_http_server
run_server_forever = _impl.run_server_forever
main = _impl.main

if __name__ == '__main__':
    import sys
    raise SystemExit(main())
