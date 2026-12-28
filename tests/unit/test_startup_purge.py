import logging
import threading

import pytest

from app import background


def test_purge_runs_in_the_background_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = threading.Event()
    monkeypatch.setattr(background, "_purge_once", ran.set)

    thread = background.start_startup_purge(enabled=True)

    assert thread is not None
    thread.join(timeout=5)
    assert ran.is_set()


def test_nothing_runs_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(background, "_purge_once", lambda: pytest.fail("should not run"))
    assert background.start_startup_purge(enabled=False) is None


def test_a_failing_purge_is_logged_not_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom() -> None:
        raise RuntimeError("database asleep")

    monkeypatch.setattr(background, "_purge_once", boom)
    with caplog.at_level(logging.ERROR):
        thread = background.start_startup_purge(enabled=True)
        assert thread is not None
        thread.join(timeout=5)
    assert "startup phone purge failed" in caplog.text
    assert "RuntimeError" in caplog.text
