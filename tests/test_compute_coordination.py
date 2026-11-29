from unittest.mock import Mock

import pytest

from donghak_stock_vision.storage.compute_coordination import execution_budget, shutdown_margin


def test_worker_budget_respects_server_deadline() -> None:
    lease = Mock(expired=False)
    lease.remaining_seconds.return_value = 350.0
    assert execution_budget(lease, 300, 30) == 300
    lease.remaining_seconds.return_value = 329.0
    with pytest.raises(ValueError, match="compute_lease_budget_insufficient"):
        execution_budget(lease, 300, 30)
    lease.expired = True
    with pytest.raises(ValueError, match="compute_lease_budget_insufficient"):
        execution_budget(lease, 300, 30)


def test_shutdown_margin_cannot_be_reduced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DSV_COMPUTE_SHUTDOWN_MARGIN_SECONDS", "10")
    with pytest.raises(ValueError, match="compute_shutdown_margin_invalid"):
        shutdown_margin()
