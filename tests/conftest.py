"""
Shared pytest fixtures for the producer-module tests.

Fixtures here patch module-import-time side effects (env var requirements,
Kafka + praw clients) so tests can re-import `src.producers.*` modules
safely via importlib.
"""

from __future__ import annotations

import importlib
import sys
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def import_producer_module():
    """Factory: re-import a `src.producers.*` module after patching its
    import-time side effects (env vars, Kafka producer factory, praw client).

    Usage: ``mod = import_producer_module("simulated_producer", env=..., praw_ok=True)``
    """
    def _get(module_name: str, env: dict | None = None, *, praw_ok: bool = False,
             env_clear: bool = False) -> object:
        # Accept both "simulated_producer" and "src.producers.simulated_producer".
        full_name = (
            module_name
            if module_name.startswith("src.producers.")
            else f"src.producers.{module_name}"
        )
        env = env or {}

        # Producer factory is mocked so nothing connects to Kafka on import.
        fake_producer = MagicMock()
        fake_producer.send.return_value = MagicMock(
            get=lambda timeout=10: True
        )

        patchers = [
            patch("src.producers.base_producer.make_producer", return_value=fake_producer),
            # env_clear=True wipes inherited CI env (e.g. REDDIT_CLIENT_ID=test)
            # so "missing creds" tests are hermetic regardless of the runner.
            patch.dict("os.environ", env, clear=env_clear),
        ]
        if praw_ok:
            # Fake a praw module so the import-time `import praw` and the
            # connectivity check (`reddit.subreddit(...).fullname`) succeed.
            praw_mod = MagicMock()
            praw_mod.Reddit.return_value.subreddit.return_value.fullname = "t5_test"
            def fake_import(name, *args, **kwargs):
                if name == "praw":
                    return praw_mod
                return importlib.import_module(name)
            patchers.append(patch("builtins.__import__", side_effect=fake_import))

        for p in patchers:
            p.start()
        try:
            if full_name in sys.modules:
                del sys.modules[full_name]
            return importlib.import_module(full_name)
        finally:
            for p in reversed(patchers):
                p.stop()

    return _get