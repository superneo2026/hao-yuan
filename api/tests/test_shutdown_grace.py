from __future__ import annotations

import main


def _grace(monkeypatch, raw):
    if raw is None:
        monkeypatch.delenv("HAOYUAN_SHUTDOWN_GRACE", raising=False)
    else:
        monkeypatch.setenv("HAOYUAN_SHUTDOWN_GRACE", raw)
    return main._shutdown_grace_seconds()


def test_default_grace_is_ten_seconds(monkeypatch):
    assert _grace(monkeypatch, None) == 10
    assert _grace(monkeypatch, "") == 10
    assert _grace(monkeypatch, "   ") == 10


def test_explicit_grace_is_honoured(monkeypatch):
    assert _grace(monkeypatch, "25") == 25


def test_zero_means_stop_immediately(monkeypatch):
    # Documented in deploy/README.md: 0 exits without draining.
    assert _grace(monkeypatch, "0") == 0


def test_invalid_or_negative_values_fall_back_to_default(monkeypatch):
    assert _grace(monkeypatch, "abc") == 10
    assert _grace(monkeypatch, "-5") == 10
