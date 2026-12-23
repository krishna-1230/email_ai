"""Demo mode: fictional mail, a scripted model and an in-memory calendar.

Nothing here touches the network. The analysis and drafts are written by hand;
only the retrieval of past replies and the calendar logic are computed.
"""

import copy
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from backend.context_analyzer import ThreadAnalysis
from backend.reply_generator import TONES, Drafts
from backend.style_memory import HashingEmbedder, LocalStore, StyleMemory

ME = "sam.rivera@example.com"
ME_NAME = "Sam Rivera"


def _next(weekday, today):
    return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)


def _message(mid, sender, subject, day, body, to=ME):
    return {"id": mid, "sender": sender, "to": to, "reply_to": "", "subject": subject,
            "date": day.strftime("%a, %d %b %Y"), "message_id": f"<{mid}@example.com>",
            "references": "", "body": body}


def threads(today):
    ago = lambda n: today - timedelta(days=n)
    return [
        {"thread_id": "demo-kickoff", "messages": [
            _message("k1", "Priya Nair <priya@example.com>", "Dashboard kickoff", ago(2),
                     "Hi Sam,\n\nWe signed off the budget for the reporting dashboard. "
                     "Could you send a rough timeline?\n\nPriya"),
            _message("k2", f"{ME_NAME} <{ME}>", "Re: Dashboard kickoff", ago(2),
                     "Hi Priya,\n\nGreat news. I'll put a timeline together this week.\n\nCheers,\nSam",
                     to="priya@example.com"),
            _message("k3", "Priya Nair <priya@example.com>", "Re: Dashboard kickoff", ago(0),
                     "Thanks Sam. Can we meet on Thursday to walk through the timeline? "
                     "30 minutes should be enough. I'd also like to know whether the export "
                     "to Excel fits in the first release.\n\nPriya"),
        ]},
        {"thread_id": "demo-outage", "messages": [
            _message("o1", "Marcus Bell <marcus@example.com>", "URGENT: checkout failing", ago(0),
                     "Sam,\n\nSince this morning about one in five checkouts fails with a payment "
                     "timeout. We are losing orders and the sale starts tomorrow at 9. I need to "
                     "know today what is wrong and when it will be fixed.\n\nMarcus"),
        ]},
        {"thread_id": "demo-proveedor", "messages": [
            _message("p1", "Lucía Ortega <lucia@example.com>", "Entrega de los sensores", ago(1),
                     "Hola Sam,\n\nEl envío de los sensores se retrasa una semana por un problema "
                     "en la aduana. ¿Os sirve recibir la mitad el lunes y el resto después?\n\n"
                     "Un saludo,\nLucía"),
        ]},
    ]


PAST_REPLIES = [
    ("Timeline for the pilot",
     "Hi Ana,\n\nHappy to. Rough plan: two weeks to build, one week to test. I'll confirm the "
     "dates once I've checked the data.\n\nCheers,\nSam"),
    ("Payment errors on checkout",
     "Hi Tom,\n\nOn it now. I'll check the payment logs first and send you what I find by 3pm, "
     "even if it's only partial.\n\nCheers,\nSam"),
    ("Delivery slipping",
     "Hi Jo,\n\nThanks for the heads up. A partial delivery works for us, please go ahead and "
     "send the first half.\n\nCheers,\nSam"),
    ("Meeting about the export feature",
     "Hi Lee,\n\nSure, let's talk it through. I've got time in the afternoon, send an invite "
     "for whatever suits you.\n\nCheers,\nSam"),
]

_SCRIPT = {
    "Dashboard kickoff": {
        "analysis": dict(
            summary="Priya has budget sign-off for the dashboard and now wants to review the timeline together.",
            key_points=["Agree a 30 minute meeting on Thursday", "Say whether Excel export is in the first release"],
            sentiment="positive", tone="friendly, businesslike", urgency="medium", meeting_requested=True),
        "formal": "Thank you, Priya. I would be glad to walk you through the timeline on Thursday. "
                  "I will also confirm then whether the Excel export can be part of the first release.",
        "casual": "Thursday works for me. I'll bring the timeline and we can figure out the Excel export together.",
        "direct": "Yes to Thursday, 30 minutes. Excel export: [in / not in] the first release.",
    },
    "URGENT: checkout failing": {
        "analysis": dict(
            summary="About 20% of checkouts are timing out on payment and a sale starts tomorrow morning.",
            key_points=["Cause of the payment timeouts", "A fix time, today", "Risk to tomorrow's 9:00 sale"],
            sentiment="negative", tone="stressed, demanding", urgency="high", meeting_requested=False),
        "formal": "Marcus, I understand the urgency and I am investigating the payment timeouts now. "
                  "I will send you my findings and an estimated fix time by [time] today.",
        "casual": "Marcus, I'm on it. Digging into the payment timeouts now and I'll update you by [time].",
        "direct": "Investigating the timeouts now. Cause and fix time by [time] today.",
    },
    "Entrega de los sensores": {
        "analysis": dict(
            summary="The sensor shipment is a week late because of customs; Lucía offers half on Monday.",
            key_points=["Accept or refuse a split delivery", "Half arrives Monday, the rest later"],
            sentiment="neutral", tone="polite, apologetic", urgency="medium", meeting_requested=False),
        "formal": "Gracias por avisar, Lucía. Podemos aceptar la entrega de la mitad el lunes. "
                  "¿Podría confirmarnos la fecha prevista para el resto?",
        "casual": "¡Gracias por el aviso! La mitad el lunes nos sirve. ¿Cuándo llegaría el resto?",
        "direct": "Sí, enviad la mitad el lunes. Necesito fecha para el resto.",
    },
}

_TRANSLATION = (
    "Hi Sam,\n\nThe sensor shipment is delayed by a week because of a customs problem. "
    "Would it work for you to receive half on Monday and the rest later?\n\nBest,\nLucía"
)


class DemoModel:
    """Stands in for the chat model. It answers only for the bundled threads."""

    def __init__(self, today):
        self.today = today

    def _script(self, prompt):
        subjects = re.findall(r"(?m)^Subject: (?:Re: )?(.+)$", prompt.to_messages()[-1].content)
        if not subjects or subjects[-1] not in _SCRIPT:
            raise ValueError("The demo model only knows the bundled threads.")
        return subjects[-1], _SCRIPT[subjects[-1]]

    def with_structured_output(self, schema):
        def answer(prompt):
            subject, script = self._script(prompt)
            if schema is ThreadAnalysis:
                requested = _next(3, self.today) if script["analysis"]["meeting_requested"] else None
                return ThreadAnalysis(requested_date=requested, **script["analysis"])
            # Borrow greeting and sign-off from the closest past reply, so the
            # effect of retrieval is visible without a real model.
            example = re.search(r"\[Reply 1, answering: [^\]]*\]\n(.*?)(?:\n\n\[Reply 2|\n</examples>)",
                                prompt.to_messages()[-1].content, re.S)
            greeting, closing = "", ""
            if example:
                lines = example.group(1).strip().split("\n")
                if len(lines) > 2 and lines[0].endswith(","):
                    other = _NAMES[subject]
                    greeting = f"{lines[0].split()[0].rstrip(',')} {other},\n\n"
                    closing = "\n\n" + example.group(1).strip().rsplit("\n\n", 1)[-1]
            return Drafts(**{tone: f"{greeting}{script[tone]}{closing}" for tone in TONES})

        return RunnableLambda(answer)

    def __call__(self, prompt):
        """Plain invocation, which is only used for translation."""
        if "envío de los sensores" in prompt.to_messages()[-1].content:
            return AIMessage(content=_TRANSLATION)
        raise ValueError("The demo can only translate the Spanish message, into English.")


_NAMES = {"Dashboard kickoff": "Priya", "URGENT: checkout failing": "Marcus", "Entrega de los sensores": "Lucía"}


class DemoMailbox:
    def __init__(self, today):
        self._threads = threads(today)

    def address(self):
        return ME

    def get_threads(self, max_results=10):
        return copy.deepcopy(self._threads[:max_results])


class DemoSender:
    """Records instead of sending."""

    def __init__(self):
        self.outbox = []

    def send(self, message, thread_id):
        self.outbox.append((thread_id, message))


def style_memory():
    memory = StyleMemory(LocalStore(), HashingEmbedder())
    for subject, reply in PAST_REPLIES:
        memory.remember(reply, subject)
    return memory


class _Request:
    def __init__(self, action):
        self.execute = action


class _Events:
    def __init__(self, store):
        self.store = store

    def list(self, timeMin, maxResults, **_):
        def run():
            def start(event):
                value = event["start"].get("dateTime") or event["start"]["date"] + "T00:00:00+00:00"
                return datetime.fromisoformat(value)

            after = datetime.fromisoformat(timeMin)
            items = sorted((e for e in self.store.values() if start(e) >= after), key=start)
            return {"items": copy.deepcopy(items[:maxResults])}

        return _Request(run)

    def get(self, calendarId, eventId):
        return _Request(lambda: copy.deepcopy(self.store[eventId]))

    def insert(self, calendarId, body, sendUpdates):
        def run():
            event = {**body, "id": f"demo{len(self.store) + 1}-{body['start']['dateTime']}"}
            self.store[event["id"]] = event
            return event

        return _Request(run)

    def patch(self, calendarId, eventId, body, sendUpdates):
        def run():
            self.store[eventId].update(body)
            return self.store[eventId]

        return _Request(run)

    def delete(self, calendarId, eventId, sendUpdates):
        return _Request(lambda: self.store.pop(eventId) and None)


class DemoCalendarService:
    """The part of the Google Calendar client the scheduler uses."""

    def __init__(self, today: date, timezone="UTC"):
        self.zone = ZoneInfo(timezone)
        self.store = {}
        self._events = _Events(self.store)
        day, added = today, 0
        meetings = [("Team stand-up", 9, 0, 30), ("Design review", 11, 0, 60), ("1:1 with Dana", 14, 30, 30)]
        while added < 8:
            day += timedelta(days=1)
            if day.weekday() >= 5:
                continue
            added += 1
            title, hour, minute, length = meetings[added % len(meetings)]
            start = datetime(day.year, day.month, day.day, hour, minute, tzinfo=self.zone)
            self._events.insert("primary", {
                "summary": title,
                "start": {"dateTime": start.isoformat()},
                "end": {"dateTime": (start + timedelta(minutes=length)).isoformat()},
                "attendees": [{"email": "dana@example.com"}],
            }, "none").execute()

    def events(self):
        return self._events

    def settings(self):
        zone = self.zone.key
        return type("Settings", (), {"get": lambda _, setting: _Request(lambda: {"value": zone})})()

    def freebusy(self):
        def query(body):
            def run():
                busy = [{"start": e["start"]["dateTime"], "end": e["end"]["dateTime"]}
                        for e in self.store.values() if "dateTime" in e["start"]]
                return {"calendars": {"primary": {"busy": busy}}}

            return _Request(run)

        return type("FreeBusy", (), {"query": lambda _, body: query(body)})()
