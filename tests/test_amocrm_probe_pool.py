"""amoCRM readiness probe must not wait behind a busy shared thread pool."""
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

import src.services.core.crm.amocrm.auth as auth_mod


@pytest.mark.asyncio
async def test_probe_runs_while_default_pool_is_blocked():
    loop = asyncio.get_running_loop()
    busy = ThreadPoolExecutor(max_workers=1)
    loop.set_default_executor(busy)
    release = threading.Event()
    blocker = loop.run_in_executor(None, release.wait)  # fills the shared pool
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(auth_mod._PROBE_EXECUTOR, lambda: True), timeout=2)
        assert result is True
        # the same call through the shared pool would still be queued
        queued = loop.run_in_executor(None, lambda: True)
        await asyncio.sleep(0.2)
        assert not queued.done()
    finally:
        release.set()
        await blocker


def test_probe_timeout_fits_inside_readiness_ceiling():
    connect, read = auth_mod.PROBE_TIMEOUT
    assert connect + read < 8.0
