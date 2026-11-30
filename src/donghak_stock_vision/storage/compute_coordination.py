"""Bounded external compute reservation for supervised research workers."""

import math
import os
import signal
import subprocess
import time

from tris_local_ai import ComputeLease

# Existing worker shutdown uses two five-second waits. Reserve extra time
# for checking the process group and the coordinator's release acknowledgement.
DEFAULT_SHUTDOWN_MARGIN_SECONDS = 30.0


def shutdown_margin() -> float:
    value = float(
        os.environ.get("DSV_COMPUTE_SHUTDOWN_MARGIN_SECONDS", DEFAULT_SHUTDOWN_MARGIN_SECONDS)
    )
    if not math.isfinite(value) or value < DEFAULT_SHUTDOWN_MARGIN_SECONDS:
        raise ValueError("compute_shutdown_margin_invalid")
    return value


def execution_budget(lease: ComputeLease, timeout: float, margin: float) -> float:
    remaining = float(lease.remaining_seconds())
    if (
        not math.isfinite(remaining)
        or not math.isfinite(timeout)
        or not math.isfinite(margin)
        or timeout <= 0
        or margin < DEFAULT_SHUTDOWN_MARGIN_SECONDS
        or lease.expired
        or remaining <= timeout + margin
    ):
        raise ValueError("compute_lease_budget_insufficient")
    return min(timeout, remaining - margin)


def group_exists(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    return True


def stop_group(child: subprocess.Popen[bytes]) -> None:
    """Terminate the whole group even when its original leader has exited."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            child.poll()
            if not group_exists(child.pid):
                child.wait(timeout=1)
                return
            time.sleep(0.05)
    raise RuntimeError("compute_worker_group_exit_unverified")
