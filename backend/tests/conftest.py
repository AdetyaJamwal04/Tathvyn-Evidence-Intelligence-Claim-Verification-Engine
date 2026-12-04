"""Pytest configuration and clean shutdown hooks for external HTTP/HF clients."""

import logging
from collections.abc import Iterator

import pytest


@pytest.fixture(scope="session", autouse=True)
def _isolate_unit_test_settings() -> Iterator[None]:
    """Prevent developer .env files from altering deterministic unit-test defaults."""
    from tathvyn.common import config as cfg_mod

    cfg_mod.get_settings.cache_clear()
    monkey = pytest.MonkeyPatch()
    monkey.setitem(cfg_mod.Settings.model_config, "env_file", None)
    yield
    monkey.undo()
    cfg_mod.get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def _clean_external_http_sessions() -> Iterator[None]:
    """Close shared third-party HTTP sessions cleanly before interpreter shutdown."""
    yield
    logging.raiseExceptions = False
    try:
        from huggingface_hub.utils._http import close_session

        close_session()
    except Exception:
        pass
