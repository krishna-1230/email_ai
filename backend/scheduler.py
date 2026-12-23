"""Google Calendar: free slots, create, update, cancel.

Every datetime in and out of this class is in the user's calendar time zone.
"""

import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.errors import CalendarError

logger = logging.getLogger(__name__)

WORK_START, WORK_END = time(9), time(17)
STEP = timedelta(minutes=30)
EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


def parse_attendees(text):
    """Split a comma-separated field, refusing bad addresses instead of dropping them."""
    addresses = [a.strip() for a in text.split(",") if a.strip()]
    bad = [a for a in addresses if not EMAIL.match(a)]
    if bad:
        raise CalendarError(f"Not an email address: {', '.join(bad)}")
    return addresses


def _parse(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class MeetingScheduler:
    def __init__(self, service, default_timezone="UTC", clock=None):
        self.service = service
        self.default_timezone = default_timezone
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._zone = None

    def _call(self, what, request):
        try:
            return request.execute()
        except Exception as exc:  # HttpError, socket and auth errors alike
            raise CalendarError(f"Google Calendar could not {what}: {exc}") from exc

    @property
    def zone(self):
        if self._zone is None:
            try:
                name = self.service.settings().get(setting="timezone").execute()["value"]
                self._zone = ZoneInfo(name)
            except (ZoneInfoNotFoundError, KeyError, ValueError, OSError) as exc:
                logger.warning("Using TIMEZONE=%s: calendar setting unreadable (%s)", self.default_timezone, exc)
                self._zone = ZoneInfo(self.default_timezone)
            except Exception as exc:
                raise CalendarError(f"Google Calendar could not read your time zone: {exc}") from exc
        return self._zone

    def now(self):
        return self.clock().astimezone(self.zone)

    def _local(self, moment):
        # zoneinfo, unlike pytz, gives the right offset when attached directly.
        return moment.replace(tzinfo=self.zone) if moment.tzinfo is None else moment.astimezone(self.zone)

    def get_available_slots(self, start_date: date | None = None, duration_minutes=30,
                            days_ahead=7, limit=10, per_day=3):
        """Free weekday slots between 09:00 and 17:00, never in the past.

        At most `per_day` per day, so the suggestions do not all fall on one morning.
        """
        if not 15 <= duration_minutes <= 480:
            raise CalendarError("Meeting length must be between 15 and 480 minutes.")
        if not 1 <= days_ahead <= 60:
            raise CalendarError("Look-ahead must be between 1 and 60 days.")
        now = self.now()
        first = max(start_date or now.date(), now.date())
        days = [first + timedelta(days=i) for i in range(days_ahead)]
        response = self._call("check free time", self.service.freebusy().query(body={
            "timeMin": self._local(datetime.combine(first, time.min)).isoformat(),
            "timeMax": self._local(datetime.combine(days[-1] + timedelta(days=1), time.min)).isoformat(),
            "items": [{"id": "primary"}],
        }))
        # Anything unreadable must stop here: treating it as "no events" would
        # offer times the user is already booked.
        try:
            calendar = response["calendars"]["primary"]
            if calendar.get("errors"):
                raise CalendarError(f"Free/busy lookup failed: {calendar['errors']}")
            busy = [(_parse(b["start"]), _parse(b["end"])) for b in calendar["busy"]]
        except (KeyError, ValueError, TypeError) as exc:
            raise CalendarError(f"Unreadable free/busy answer: {exc}") from exc

        length = timedelta(minutes=duration_minutes)
        slots = []
        for day in days:
            if day.weekday() >= 5:
                continue
            start = self._local(datetime.combine(day, WORK_START))
            closing = self._local(datetime.combine(day, WORK_END))
            found = 0
            while start + length <= closing and found < per_day and len(slots) < limit:
                end = start + length
                if start >= now and not any(start < b_end and end > b_start for b_start, b_end in busy):
                    slots.append({"start": start, "end": end})
                    found += 1
                    start = end
                    # Stay on the half hour after an odd length such as 45 minutes.
                    start += timedelta(minutes=-start.minute % 30)
                else:
                    start += STEP
        return slots

    def _times(self, start, end):
        start, end = self._local(start), self._local(end)
        if end <= start:
            raise CalendarError("The meeting must end after it starts.")
        name = self.zone.key
        return (
            {"dateTime": start.isoformat(), "timeZone": name},
            {"dateTime": end.isoformat(), "timeZone": name},
        )

    def schedule_meeting(self, start_time, end_time, attendees, summary,
                         description="", location="", send_invites=True):
        if not summary.strip():
            raise CalendarError("A meeting needs a title.")
        if not attendees:
            raise CalendarError("Add at least one attendee.")
        start, end = self._times(start_time, end_time)
        body = {
            "summary": summary.strip(),
            "description": description,
            "location": location,
            "start": start,
            "end": end,
            "attendees": [{"email": a} for a in attendees],
        }
        return self._call("create the meeting", self.service.events().insert(
            calendarId="primary", body=body, sendUpdates="all" if send_invites else "none"))

    def get_upcoming_meetings(self, max_results=15):
        result = self._call("list your meetings", self.service.events().list(
            calendarId="primary",
            timeMin=self.clock().astimezone(timezone.utc).isoformat(),
            maxResults=max_results,
            singleEvents=True,
            orderBy="startTime",
        ))
        meetings = []
        for event in result.get("items", []):
            start, end = event.get("start", {}), event.get("end", {})
            all_day = "dateTime" not in start
            meetings.append({
                "id": event["id"],
                "summary": event.get("summary", "(no title)"),
                "all_day": all_day,
                "start": date.fromisoformat(start["date"]) if all_day else self._local(_parse(start["dateTime"])),
                "end": date.fromisoformat(end["date"]) if all_day else self._local(_parse(end["dateTime"])),
                "attendees": [a["email"] for a in event.get("attendees", []) if "email" in a],
                "location": event.get("location", ""),
                "description": event.get("description", ""),
            })
        return meetings

    def update_meeting(self, event_id, *, summary, description, location, attendees,
                       start_time=None, end_time=None, send_updates=True):
        """Patch a meeting. Leaving both times unset keeps them, as for all-day events."""
        if not summary.strip():
            raise CalendarError("A meeting needs a title.")
        current = self._call("find that meeting", self.service.events().get(calendarId="primary", eventId=event_id))
        known = {a.get("email"): a for a in current.get("attendees", [])}
        body = {
            "summary": summary.strip(),
            "description": description,
            "location": location,
            # Reuse existing entries so RSVP answers survive the edit.
            "attendees": [known.get(a, {"email": a}) for a in attendees],
        }
        if start_time and end_time:
            body["start"], body["end"] = self._times(start_time, end_time)
        return self._call("update the meeting", self.service.events().patch(
            calendarId="primary", eventId=event_id, body=body,
            sendUpdates="all" if send_updates else "none"))

    def cancel_meeting(self, event_id, notify_attendees=True):
        self._call("cancel the meeting", self.service.events().delete(
            calendarId="primary", eventId=event_id, sendUpdates="all" if notify_attendees else "none"))
