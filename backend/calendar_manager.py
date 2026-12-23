"""Streamlit screens for the calendar."""

from datetime import datetime, timedelta

import streamlit as st

from backend.errors import CalendarError
from backend.scheduler import parse_attendees

DURATIONS = [15, 30, 45, 60, 90, 120]


def slot_label(slot):
    return f"{slot['start']:%a %d %b, %H:%M} to {slot['end']:%H:%M %Z}"


def _minutes(value):
    return f"{value} minutes"


class CalendarManager:
    def __init__(self, scheduler):
        self.scheduler = scheduler

    def render_calendar_management_ui(self):
        st.header("Calendar")
        if notice := st.session_state.pop("calendar_notice", None):
            st.success(notice)
        upcoming, new, free = st.tabs(["Upcoming", "New meeting", "Free slots"])
        # Free slots render before the form so a chosen slot can prefill it.
        for tab, section in ((upcoming, self._upcoming), (free, self._free_slots), (new, self._new_meeting)):
            with tab:
                try:
                    section()
                except CalendarError as exc:
                    st.error(str(exc))

    def _done(self, notice):
        st.session_state.calendar_notice = notice
        st.session_state.pop("cancelling", None)
        st.session_state.pop("editing", None)
        st.rerun()

    def _upcoming(self):
        meetings = self.scheduler.get_upcoming_meetings()
        if not meetings:
            st.info("Nothing coming up.")
        for meeting in meetings:
            key = meeting["id"]
            when = (f"{meeting['start']:%a %d %b} (all day)" if meeting["all_day"]
                    else slot_label(meeting))
            with st.container(border=True):
                st.text(f"{meeting['summary']}\n{when}")
                details = [meeting["location"], ", ".join(meeting["attendees"]), meeting["description"]]
                if any(details):
                    st.text("\n".join(d for d in details if d))
                edit, cancel = st.columns(2)
                if edit.button("Edit", key=f"edit_{key}"):
                    st.session_state.editing = key
                if cancel.button("Cancel meeting", key=f"cancel_{key}"):
                    st.session_state.cancelling = key
                if st.session_state.get("cancelling") == key:
                    st.warning("Cancel this meeting? Attendees will be notified.")
                    if st.button("Yes, cancel it", key=f"confirm_cancel_{key}"):
                        self.scheduler.cancel_meeting(key)
                        self._done("Meeting cancelled.")
                if st.session_state.get("editing") == key:
                    self._edit_form(meeting)

    def _edit_form(self, meeting):
        key = meeting["id"]
        with st.form(f"edit_form_{key}"):
            title = st.text_input("Title", value=meeting["summary"], key=f"et_{key}")
            description = st.text_area("Description", value=meeting["description"], key=f"ed_{key}")
            location = st.text_input("Location", value=meeting["location"], key=f"el_{key}")
            attendees = st.text_input("Attendees (comma separated)",
                                      value=", ".join(meeting["attendees"]), key=f"ea_{key}")
            start = end = None
            if meeting["all_day"]:
                st.caption("All-day event: the date is left unchanged.")
            else:
                left, middle, right = st.columns(3)
                day = left.date_input("Date", meeting["start"].date(), key=f"eday_{key}")
                clock = middle.time_input("Start", meeting["start"].time(), key=f"etime_{key}")
                current = int((meeting["end"] - meeting["start"]).total_seconds() // 60)
                options = sorted(set(DURATIONS) | {current})
                length = right.selectbox("Length", options, index=options.index(current),
                                         format_func=_minutes, key=f"elen_{key}")
                start = datetime.combine(day, clock)
                end = start + timedelta(minutes=length)
            if st.form_submit_button("Save changes"):
                self.scheduler.update_meeting(
                    key, summary=title, description=description, location=location,
                    attendees=parse_attendees(attendees), start_time=start, end_time=end)
                self._done("Meeting updated.")

    def _free_slots(self):
        left, right = st.columns(2)
        days = left.slider("Look ahead (days)", 1, 14, 7)
        length = right.selectbox("Meeting length", DURATIONS, index=1, format_func=_minutes, key="free_length")
        if st.button("Find free slots"):
            st.session_state.free_slots = (
                length, self.scheduler.get_available_slots(duration_minutes=length, days_ahead=days))
        if "free_slots" not in st.session_state:
            return
        found_length, slots = st.session_state.free_slots
        if not slots:
            st.warning("No free weekday slot between 09:00 and 17:00 in that window.")
        for index, slot in enumerate(slots):
            if st.button(f"Use {slot_label(slot)}", key=f"free_{index}"):
                st.session_state.new_day = slot["start"].date()
                st.session_state.new_start = slot["start"].time()
                st.session_state.new_length = found_length
                st.info("Filled into the New meeting tab.")

    def _new_meeting(self):
        tomorrow = self.scheduler.now().date() + timedelta(days=1)
        st.session_state.setdefault("new_day", tomorrow)
        st.session_state.setdefault("new_start", datetime.min.replace(hour=10).time())
        st.session_state.setdefault("new_length", 30)
        with st.form("new_meeting"):
            title = st.text_input("Title", key="new_title")
            description = st.text_area("Description", key="new_description")
            left, middle, right = st.columns(3)
            day = left.date_input("Date", key="new_day")
            clock = middle.time_input("Start", key="new_start")
            length = right.selectbox("Length", DURATIONS, format_func=_minutes, key="new_length")
            location = st.text_input("Location", key="new_location")
            attendees = st.text_input("Attendees (comma separated)", key="new_attendees")
            invite = st.checkbox("Email invitations to attendees", value=True)
            st.caption(f"Times are in {self.scheduler.zone.key}.")
            if st.form_submit_button("Create meeting"):
                start = datetime.combine(day, clock)
                self.scheduler.schedule_meeting(
                    start, start + timedelta(minutes=length), parse_attendees(attendees),
                    title, description, location, send_invites=invite)
                self._done("Meeting created.")
