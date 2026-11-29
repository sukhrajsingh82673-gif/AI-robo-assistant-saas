import inspect

import api_server
from core.action_envelope import AsynchronousCommandBus


def test_api_server_hydrates_integration_flags_before_serving():
    source = inspect.getsource(api_server.run_server)
    assert "ensure_integration_bootstrap" in source
    assert source.index("ensure_integration_bootstrap") < source.index("serve_forever")


def test_worker_hydrates_integration_flags_before_claiming_work():
    source = inspect.getsource(AsynchronousCommandBus.run_worker)
    assert "ensure_integration_bootstrap" in source
    assert source.index("ensure_integration_bootstrap") < source.index("while not self._stop_event")
