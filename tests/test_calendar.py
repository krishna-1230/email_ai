from datetime import date, datetime, timedelta, timezone

import pytest

from backend.demo import DemoCalendarService
from backend.errors import CalendarError
from backend.scheduler import MeetingScheduler, parse_attendees

MONDAY = date(2027, 1, 4)


def scheduler(zone="Asia/Kolkata", now=datetime(2027, 1, 4, 6, 0, tzinfo=timezone.utc)):
    service = DemoCalendarService(MONDAY, zone)
    service.store.clear()
    return MeetingScheduler(service, zone, clock=lambda: now), service


def book(sched, start, minutes=60):
    return sched.schedule_meeting(start, start + timedelta(minutes=minutes), ["a@example.com"], "Busy")


def test_local_times_get_the_real_offset():
    sched, _ = scheduler()
    event = book(sched, datetime(2027, 1, 5, 10, 0))
    assert event["start"]["dateTime"] == "2027-01-05T10:00:00+05:30"


def test_no_slot_is_in_the_past():
    sched, _ = scheduler()  # 06:00 UTC is 11:30 in Kolkata
    first = sched.get_available_slots(days_ahead=1)[0]["start"]
    assert (first.hour, first.minute) == (11, 30)


def test_busy_time_given_in_utc_is_respected():
    sched, service = scheduler()
    service.store["x"] = {"id": "x", "start": {"dateTime": "2027-01-05T03:30:00Z"},  # 09:00 local
                          "end": {"dateTime": "2027-01-05T06:00:00Z"}}  # 11:30 local
    first = sched.get_available_slots(date(2027, 1, 5), days_ahead=1)[0]["start"]
    assert (first.hour, first.minute) == (11, 30)


def test_slots_skip_weekends_and_spread_over_days():
    sched, _ = scheduler()
    slots = sched.get_available_slots(date(2027, 1, 8), days_ahead=4, limit=10)  # Fri to Mon
    assert [s["start"].day for s in slots] == [8, 8, 8, 11, 11, 11]
    assert all(s["end"].hour <= 17 for s in slots)


def test_business_hours_hold_across_a_clock_change():
    sched, _ = scheduler("Europe/London", datetime(2027, 3, 26, 0, 0, tzinfo=timezone.utc))
    slots = sched.get_available_slots(days_ahead=4)
    assert {(s["start"].hour, s["start"].utcoffset()) for s in slots if s["start"].minute == 0} >= {
        (9, timedelta(0)), (9, timedelta(hours=1))}


@pytest.mark.parametrize("answer", [
    {}, {"calendars": {"primary": {"errors": [{"reason": "notFound"}]}}},
    {"calendars": {"primary": {"busy": [{"start": "rubbish", "end": "rubbish"}]}}}])
def test_unreadable_free_busy_never_looks_free(answer):
    sched, service = scheduler()
    request = type("R", (), {"execute": lambda self: answer})()
    service.freebusy = lambda: type("F", (), {"query": lambda self, body: request})()
    with pytest.raises(CalendarError):
        sched.get_available_slots()


def test_calendar_outage_raises():
    sched, service = scheduler()

    def offline(**kwargs):
        raise OSError("offline")

    service.events().list = offline
    service.events = lambda: type("E", (), {"list": lambda self, **k: type(
        "R", (), {"execute": lambda self: offline()})()})()
    with pytest.raises(CalendarError):
        sched.get_upcoming_meetings()


def test_create_edit_cancel_keeps_rsvp_and_all_day_dates():
    sched, service = scheduler()
    event = book(sched, datetime(2027, 1, 6, 10, 0))
    service.store[event["id"]]["attendees"][0]["responseStatus"] = "accepted"
    sched.update_meeting(event["id"], summary="New", description="", location="",
                         attendees=["a@example.com", "b@example.com"])
    stored = service.store[event["id"]]
    assert stored["attendees"][0]["responseStatus"] == "accepted" and stored["start"] == event["start"]
    sched.cancel_meeting(event["id"])
    assert sched.get_upcoming_meetings() == []


def test_bad_attendees_and_times_are_refused():
    sched, _ = scheduler()
    with pytest.raises(CalendarError, match="bob"):
        parse_attendees("a@example.com, bob")
    with pytest.raises(CalendarError):
        book(sched, datetime(2027, 1, 6, 10, 0), minutes=0)
    with pytest.raises(CalendarError):
        sched.schedule_meeting(datetime(2027, 1, 6, 10), datetime(2027, 1, 6, 11), [], "x")
