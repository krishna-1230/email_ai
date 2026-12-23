import base64
import smtplib

import pytest

from backend.email_reader import EmailReader, parse_message, reply_recipient, strip_quoted
from backend.errors import MailError, ModelError
from backend.simple_email_sender import SmtpSender, build_reply
from backend.translator import EmailTranslator


def part(mime, text, charset="utf-8"):
    return {"mimeType": mime, "body": {"data": base64.urlsafe_b64encode(text.encode(charset)).decode().rstrip("=")},
            "headers": [{"name": "Content-Type", "value": f'{mime}; charset="{charset}"'}]}


def message(payload, **headers):
    payload["headers"] = [{"name": k.replace("_", "-"), "value": v} for k, v in headers.items()]
    return {"id": "m", "payload": payload}


def test_nested_multipart_and_other_charsets_are_read():
    payload = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "multipart/alternative", "parts": [part("text/plain", "café", "iso-8859-1")]},
        {**part("text/plain", "attached file"), "filename": "a.txt"},
    ]}
    assert parse_message(message(payload, From="a@example.com"))["body"] == "café"


def test_html_only_mail_becomes_text():
    payload = {"mimeType": "multipart/alternative",
               "parts": [part("text/html", "<style>x{}</style><p>Hi &amp; bye</p><p>Sam</p>")]}
    assert parse_message(message(payload))["body"] == "Hi & bye\nSam"


def test_quoted_history_is_not_learned_as_style():
    assert strip_quoted("Sure.\n\nOn Mon, 4 Jan, A <a@x.com>\nwrote:\n> old") == "Sure."


def thread(**latest):
    base = {"subject": "Plan", "sender": "Ann <ann@example.com>", "to": "me@example.com", "reply_to": "",
            "message_id": "<2@x>", "references": "<1@x>"}
    return {"thread_id": "t", "messages": [{**base, **latest}]}


def test_reply_goes_to_the_other_person():
    assert reply_recipient(thread(), "me@example.com") == "ann@example.com"
    assert reply_recipient(thread(reply_to="list@example.com"), "me@example.com") == "list@example.com"
    own = thread(sender="Me <me@example.com>", to="bob@example.com")
    assert reply_recipient(own, "me@example.com") == "bob@example.com"


def test_reply_is_threaded():
    built = build_reply(thread(), "me@example.com", "ann@example.com", "Yes")
    assert built["Subject"] == "Re: Plan"
    assert built["In-Reply-To"] == "<2@x>" and built["References"] == "<1@x> <2@x>"


@pytest.mark.parametrize("recipient, body", [
    ("", "hi"), ("not-an-address", "hi"), ("a@x.com, b@x.com", "hi"),
    ("a@x.com\nBcc: c@x.com", "hi"), ("a@x.com", "  ")])
def test_bad_recipient_or_empty_body_is_refused(recipient, body):
    with pytest.raises(MailError):
        build_reply(thread(), "me@example.com", recipient, body)


def test_smtp_failure_raises():
    class Refusing:
        def __init__(self, *args, **kwargs):
            raise smtplib.SMTPConnectError(421, "no")

    with pytest.raises(MailError):
        SmtpSender("h", 25, "u", "p", smtp=Refusing).send(object(), "t")


def test_gmail_outage_is_not_shown_as_an_empty_inbox():
    class Broken:
        def users(self):
            return self

        def threads(self):
            return self

        def list(self, **kwargs):
            return self

        def execute(self):
            raise OSError("offline")

    with pytest.raises(MailError):
        EmailReader(Broken()).get_threads()


def test_translation_failure_raises_instead_of_echoing_the_original(demo):
    with pytest.raises(ModelError):
        EmailTranslator(demo.translator.model).translate("Bonjour, comment allez-vous aujourd'hui ?", "en")
