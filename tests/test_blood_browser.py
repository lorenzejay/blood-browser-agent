"""Offline tests for the browser tool. No browser is used."""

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


class FakeSession:
    def __init__(self, ok=True, text="done"):
        self.reply, self.calls = (ok, text), []

    def call(self, tool, **arguments):
        self.calls.append((tool, arguments))
        return self.reply


def run_with(monkeypatch, session, **arguments):
    tool = blood_browser.BloodBrowserTool()
    monkeypatch.setattr(blood_browser._SessionPool, "__contains__", lambda *_: True)
    monkeypatch.setattr(
        blood_browser.BloodBrowserTool,
        "_try",
        lambda self, _id, *rest: self._act(session, *rest),
    )
    return tool._run(**arguments)


def test_a_control_can_be_named_by_selector(monkeypatch):
    session = FakeSession()
    run_with(monkeypatch, session, action="click", ref="null", selector="#go")
    assert session.calls == [("click", {"ref": None, "selector": "#go"})]


def test_an_interaction_needs_a_ref_or_selector(monkeypatch):
    session = FakeSession()
    result = run_with(monkeypatch, session, action="fill", value="x")
    assert result == "Error: action 'fill' needs ref or selector."
    assert not session.calls


def test_a_refused_password_is_not_worked_around(monkeypatch):
    session = FakeSession(False, "Tool error: Use secret with an allowed name.")
    result = run_with(monkeypatch, session, action="fill", ref="e1", value="x")
    assert result == blood_browser.NO_PASSWORDS
