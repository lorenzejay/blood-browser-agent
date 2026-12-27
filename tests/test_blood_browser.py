"""Offline tests for the browser tool's own retry. No browser is used."""

import pytest

from tools import blood_browser

LOST = "Tool error (untrusted data): Navigation failed: net::ERR_CONNECTION_RESET."
WRONG = "Tool error (untrusted data): Navigation failed: net::ERR_NAME_NOT_RESOLVED."


@pytest.mark.parametrize(
    ("action", "results", "tries"),
    [
        ("open", [LOST, "page"], 2),
        ("open", [LOST, LOST], 2),
        ("open", ["Tool error (untrusted data): Timed out.", "page"], 2),
        ("open", [WRONG], 1),
        ("open", ["page saying it timed out"], 1),
        ("click", [LOST], 1),  # May have had an effect.
    ],
)
def test_only_safe_actions_are_repeated_after_a_blip(monkeypatch, action, results, tries):
    monkeypatch.setattr(blood_browser, "RETRY_AFTER_SECONDS", 0)
    monkeypatch.setattr(blood_browser._SessionPool, "__contains__", lambda *_: True)
    left = list(results)
    monkeypatch.setattr(
        blood_browser.BloodBrowserTool, "_try", lambda *_: left.pop(0)
    )
    result = blood_browser.BloodBrowserTool()._run(action, url="https://a.b", ref="e1")
    assert result == results[-1]
    assert len(results) - len(left) == tries
