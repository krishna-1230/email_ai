"""Drives the real Streamlit script in demo mode."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import utils.config
from backend.errors import MailError, ModelError

APP = str(Path(__file__).parent.parent / "app.py")


@pytest.fixture
def app(monkeypatch):
    # Never read the developer's .env from a test.
    monkeypatch.setattr(utils.config, "load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("APP_MODE", raising=False)
    monkeypatch.delenv("TIMEZONE", raising=False)
    monkeypatch.delenv("DEFAULT_TARGET_LANGUAGE", raising=False)
    return AppTest.from_file(APP, default_timeout=30).run()


def click(app, label):
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception
    return app


def outbox(app):
    return app.session_state["services"].sender.outbox


def test_nothing_is_sent_until_the_review_is_confirmed(app):
    click(app, "Analyse and draft replies")
    app.text_area[0].input("Thursday at 3 suits me.").run()
    click(app, "Review formal reply")
    assert outbox(app) == []
    shown = "\n".join(t.value for t in app.text)
    assert "To: priya@example.com" in shown and app.code[0].value == "Thursday at 3 suits me."

    click(app, "Send now")

    (_, message), = outbox(app)
    assert message["To"] == "priya@example.com"
    assert message.get_content().strip() == "Thursday at 3 suits me."
    saved = app.session_state["services"].memory.store.records.values()
    assert any(r["origin"] == "edited" and r["reply"] == "Thursday at 3 suits me." for r in saved)
    assert not any(b.label == "Send now" for b in app.button)


def test_back_to_editing_sends_nothing(app):
    click(app, "Analyse and draft replies")
    click(app, "Review direct reply")
    click(app, "Back to editing")
    assert outbox(app) == []


def test_bad_recipient_shows_a_message(app):
    click(app, "Analyse and draft replies")
    app.text_input[0].input("nobody").run()
    click(app, "Review casual reply")
    assert "not a single valid email address" in app.error[0].value
    assert outbox(app) == []


def test_meeting_can_be_booked_from_the_email(app):
    click(app, "Analyse and draft replies")
    click(app, "Suggest free times")
    before = len(app.session_state["services"].scheduler.get_upcoming_meetings(50))
    next(b for b in app.button if (b.key or "").startswith("slot_demo-kickoff_")).click().run()
    click(app, "Create meeting")
    assert len(app.session_state["services"].scheduler.get_upcoming_meetings(50)) == before + 1


def test_translating_the_spanish_thread(app):
    next(s for s in app.selectbox if s.label == "Thread").set_value(2).run()
    click(app, "Translate")
    assert any("customs problem" in t.value for t in app.text)


def test_calendar_view_creates_edits_and_cancels(app):
    app.radio[0].set_value("Calendar").run()
    scheduler = app.session_state["services"].scheduler
    count = len(scheduler.get_upcoming_meetings(50))
    click(app, "Find free slots")
    next(b for b in app.button if b.label.startswith("Use ")).click().run()
    app.text_input(key="new_title").input("Retro")
    app.text_input(key="new_attendees").input("a@example.com")
    click(app, "Create meeting")
    assert len(scheduler.get_upcoming_meetings(50)) == count + 1

    first = scheduler.get_upcoming_meetings()[0]["id"]
    app.button(key=f"edit_{first}").click().run()
    app.text_input(key=f"et_{first}").input("Renamed")
    click(app, "Save changes")
    assert scheduler.get_upcoming_meetings()[0]["summary"] == "Renamed"

    app.button(key=f"cancel_{first}").click().run()
    click(app, "Yes, cancel it")
    assert first not in [m["id"] for m in scheduler.get_upcoming_meetings(50)]


def test_live_mode_without_a_key_explains_itself(app, monkeypatch):
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    fresh = AppTest.from_file(APP).run()
    assert not fresh.exception and "GEMINI_API_KEY" in fresh.error[0].value


def test_editing_after_review_withdraws_the_review(app):
    click(app, "Analyse and draft replies")
    click(app, "Review formal reply")
    app.text_area[0].input("Changed my mind.").run()
    assert not any(b.label == "Send now" for b in app.button)
    assert outbox(app) == []


def test_failed_send_is_reported_and_not_remembered(app):
    click(app, "Analyse and draft replies")
    services = app.session_state["services"]
    remembered = len(services.memory.store.records)

    def fail(message, thread_id):
        raise MailError("SMTP send failed: offline")

    services.sender.send = fail
    click(app, "Review formal reply")
    click(app, "Send now")
    assert "offline" in app.error[0].value
    assert len(services.memory.store.records) == remembered


def test_model_failure_shows_an_error_and_no_drafts(app):
    def fail(thread):
        raise ModelError("The model call failed: offline")

    app.session_state["services"].analyzer.analyze_thread = fail
    click(app, "Analyse and draft replies")
    assert "offline" in app.error[0].value and not app.text_area
