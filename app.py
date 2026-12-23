"""Streamlit front end. Run with: streamlit run app.py"""

import re

import streamlit as st

from backend.calendar_manager import CalendarManager, slot_label
from backend.email_reader import reply_recipient
from backend.errors import AssistantError
from backend.reply_generator import TONES
from backend.scheduler import parse_attendees
from backend.services import demo_services, live_services
from backend.simple_email_sender import build_reply
from backend.translator import LANGUAGES
from utils import auth
from utils.config import load_settings


def plain(text):
    """Escape text from other people before Streamlit renders it as Markdown."""
    return re.sub(r"([\\`*_{}\[\]<>()#+\-.!|~$:])", r"\\\1", " ".join(text.split()))


def get_services(settings):
    if "services" not in st.session_state:
        if settings.live:
            credentials = auth.load_credentials()
            if credentials is None:
                st.warning("Sign in with Google to read your mail and calendar.")
                if not st.button("Sign in with Google"):
                    st.stop()
                credentials = auth.sign_in()
            st.session_state.services = live_services(settings, credentials)
        else:
            st.session_state.services = demo_services(settings)
    return st.session_state.services


def sidebar(settings, services):
    with st.sidebar:
        if settings.live:
            st.caption(f"Live mode, signed in as {services.me}")
        else:
            st.info("Demo mode: fictional mail, a scripted model, nothing is sent.")
        view = st.radio("View", ["Email", "Calendar"])
        language = st.selectbox(
            "Translate into", list(LANGUAGES), format_func=LANGUAGES.get,
            index=list(LANGUAGES).index(settings.target_language) if settings.target_language in LANGUAGES else 0,
        )
        st.subheader("Style memory")
        st.caption(services.memory_note)
        if settings.live:
            st.caption("Importing sends your recent replies to Gemini for embedding and stores them.")
            if st.button("Import my sent replies"):
                with st.spinner("Importing..."):
                    replies = services.mailbox.sent_replies()
                    for item in replies:
                        services.memory.remember(item["reply"], item["subject"], origin="imported")
                st.success(f"Imported {len(replies)} replies.")
            if st.button("Sign out"):
                auth.sign_out()
                st.session_state.clear()
                st.rerun()
        elif st.button("Reset demo"):
            st.session_state.clear()
            st.rerun()
    return view, language


def show_thread(services, thread, language):
    translations = st.session_state.setdefault("translations", {})
    for index, message in enumerate(thread["messages"]):
        latest = index == len(thread["messages"]) - 1
        with st.expander(plain(f"{message['sender']}  |  {message['date']}"), expanded=latest):
            st.text(message["body"] or "(no readable text)")
            key = (message["id"], language)
            if st.button("Translate", key=f"translate_{message['id']}"):
                try:
                    with st.spinner("Translating..."):
                        result = services.translator.translate(message["body"], language)
                    translations[key] = result or f"This message is already in {LANGUAGES[language]}."
                except AssistantError as exc:
                    translations.pop(key, None)
                    st.error(str(exc))
            if key in translations:
                st.divider()
                st.text(translations[key])


def analyse(services, thread):
    results = st.session_state.setdefault("results", {})
    st.session_state.pop("pending", None)
    analysis = services.analyzer.analyze_thread(thread)
    previous = results.get(thread["thread_id"], {})
    result = results[thread["thread_id"]] = {"analysis": analysis, "version": previous.get("version", 0) + 1}
    result["drafted"] = services.generator.generate_replies(thread, analysis, services.my_name)


def show_analysis(analysis):
    st.subheader("Analysis")
    st.text(analysis.summary)
    first, second = st.columns(2)
    first.metric("Urgency", analysis.urgency.title())
    second.metric("Sentiment", analysis.sentiment.title())
    st.caption(plain(f"Tone: {analysis.tone}"))
    if analysis.key_points:
        st.markdown("\n".join(f"- {plain(p)}" for p in analysis.key_points))


def show_meeting(settings, services, thread, analysis, recipient):
    st.subheader("Meeting request")
    tid = thread["thread_id"]
    slots_key, chosen_key = f"slots_{tid}", f"chosen_{tid}"
    if st.button("Suggest free times", key=f"suggest_{tid}"):
        slots = services.scheduler.get_available_slots(
            analysis.requested_date, settings.meeting_minutes, settings.days_ahead, limit=6)
        st.session_state[slots_key] = slots
        st.session_state.pop(chosen_key, None)
    if slots_key not in st.session_state:
        return
    if not st.session_state[slots_key]:
        st.warning("No free weekday slot in the search window.")
    for index, slot in enumerate(st.session_state[slots_key]):
        if st.button(slot_label(slot), key=f"slot_{tid}_{index}"):
            st.session_state[chosen_key] = slot
    if chosen_key not in st.session_state:
        return
    slot = st.session_state[chosen_key]
    with st.form(f"meeting_{tid}"):
        st.write(f"Booking {slot_label(slot)}")
        title = st.text_input("Title", value=thread["messages"][-1]["subject"])
        attendees = st.text_input("Attendees (comma separated)", value=recipient)
        invite = st.checkbox("Email invitations to attendees", value=True)
        if st.form_submit_button("Create meeting"):
            services.scheduler.schedule_meeting(
                slot["start"], slot["end"], parse_attendees(attendees), title, send_invites=invite)
            del st.session_state[chosen_key], st.session_state[slots_key]
            st.success("Meeting created.")


def show_drafts(services, thread, result, recipient):
    drafted = result["drafted"]
    tid, version = thread["thread_id"], result["version"]
    st.subheader("Draft replies")
    if drafted.memory_warning:
        st.warning(drafted.memory_warning)
    with st.expander(f"Style examples given to the model: {len(drafted.examples)}"):
        if not drafted.examples:
            st.caption("None yet. Replies you send are remembered and used next time.")
        for example in drafted.examples:
            st.caption(plain(f"{example['origin']}, answering: {example['context_subject']}"))
            st.text(example["reply"])

    for tab, tone in zip(st.tabs([t.title() for t in TONES]), TONES):
        with tab:
            original = getattr(drafted.drafts, tone)
            body = st.text_area("Edit before sending", original, height=220,
                                key=f"draft_{tid}_{version}_{tone}")
            # A review on screen must never differ from what the fields now say.
            pending = st.session_state.get("pending")
            if pending and (pending["thread_id"], pending["tone"]) == (tid, tone) and (
                    pending["body"] != body.strip() or pending["message"]["To"] != recipient.strip()):
                del st.session_state.pending
            if st.button(f"Review {tone} reply", key=f"review_{tid}_{tone}"):
                message = build_reply(thread, services.me, recipient, body)
                st.session_state.pending = {
                    "thread_id": tid, "tone": tone, "message": message, "body": body.strip(),
                    "origin": "sent" if body.strip() == original else "edited",
                }


def confirm_send(services, thread):
    pending = st.session_state.get("pending")
    if not pending or pending["thread_id"] != thread["thread_id"]:
        return
    message = pending["message"]
    with st.container(border=True):
        st.subheader("Check before sending")
        st.text(f"From: {message['From']}\nTo: {message['To']}\nSubject: {message['Subject']}")
        st.code(pending["body"], language=None, wrap_lines=True)
        send, back = st.columns(2)
        if back.button("Back to editing"):
            del st.session_state.pending
            st.rerun()
        if send.button("Send now", type="primary"):
            # Removed first, so a second click cannot send the same message twice.
            del st.session_state.pending
            services.sender.send(message, thread["thread_id"])
            notice = f"Sent to {message['To']}."
            if isinstance(getattr(services.sender, "outbox", None), list):
                notice = f"Demo: recorded a reply to {message['To']}. Nothing left this computer."
            warning = ""
            try:
                latest = thread["messages"][-1]
                services.memory.remember(pending["body"], latest["subject"], latest["body"], pending["origin"])
            except AssistantError as exc:
                warning = str(exc)
            st.session_state.send_notice = (notice, warning)
            st.rerun()


def email_view(settings, services, language):
    st.header("Email")
    if st.button("Refresh inbox") or "threads" not in st.session_state:
        with st.spinner("Loading threads..."):
            st.session_state.threads = services.mailbox.get_threads(settings.max_threads)
    threads = st.session_state.threads
    if not threads:
        st.info("No email threads found.")
        return
    index = st.selectbox(
        "Thread", range(len(threads)),
        format_func=lambda i: f"{threads[i]['messages'][-1]['subject']}  |  {threads[i]['messages'][-1]['sender']}",
    )
    thread = threads[min(index, len(threads) - 1)]
    if notice := st.session_state.pop("send_notice", None):
        st.success(notice[0])
        if notice[1]:
            st.warning(notice[1])
    show_thread(services, thread, language)

    if st.button("Analyse and draft replies", type="primary"):
        try:
            with st.spinner("Reading the thread..."):
                analyse(services, thread)
        except AssistantError as exc:
            st.error(str(exc))
    result = st.session_state.get("results", {}).get(thread["thread_id"])
    if not result:
        return
    show_analysis(result["analysis"])
    recipient = st.text_input("Reply to", reply_recipient(thread, services.mailbox.address()),
                              key=f"to_{thread['thread_id']}")
    if result["analysis"].meeting_requested:
        try:
            show_meeting(settings, services, thread, result["analysis"], recipient)
        except AssistantError as exc:  # a calendar problem must not hide the drafts
            st.error(str(exc))
    if "drafted" in result:
        show_drafts(services, thread, result, recipient)
        confirm_send(services, thread)


def main():
    st.set_page_config(page_title="Email assistant", layout="wide")
    st.title("Contextual email assistant")
    try:
        settings = load_settings()
        services = get_services(settings)
        view, language = sidebar(settings, services)
        if view == "Email":
            email_view(settings, services, language)
        else:
            CalendarManager(services.scheduler).render_calendar_management_ui()
    except AssistantError as exc:
        st.error(str(exc))


main()
