"""Build a reply and send it over SMTP, or through the Gmail API if SMTP is not set."""

import base64
import re
import smtplib
import ssl
from email.message import EmailMessage

from backend.errors import MailError

ADDRESS = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


def build_reply(thread, sender, recipient, body):
    """The exact message that will be sent. The review screen is drawn from it."""
    recipient, body = recipient.strip(), body.strip()
    if not ADDRESS.match(recipient):
        raise MailError(f"{recipient or '(empty)'} is not a single valid email address.")
    if not body:
        raise MailError("The reply is empty.")
    latest = thread["messages"][-1]
    # A header cannot contain line breaks; folded incoming subjects do.
    subject = " ".join(latest["subject"].split())
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    if latest.get("message_id"):
        message_id = latest["message_id"].strip()
        message["In-Reply-To"] = message_id
        message["References"] = " ".join(f"{latest.get('references', '')} {message_id}".split())
    message.set_content(body)
    return message


class SmtpSender:
    def __init__(self, server, port, username, password, smtp=smtplib.SMTP):
        self.server, self.port = server, port
        self.username, self.password = username, password
        self.smtp = smtp

    def send(self, message, thread_id):
        try:
            with self.smtp(self.server, self.port, timeout=30) as connection:
                connection.starttls(context=ssl.create_default_context())
                connection.login(self.username, self.password)
                connection.send_message(message)
        except (smtplib.SMTPException, OSError) as exc:
            raise MailError(f"SMTP send failed: {exc}") from exc


class GmailSender:
    def __init__(self, service):
        self.service = service

    def send(self, message, thread_id):
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        try:
            self.service.users().messages().send(
                userId="me", body={"raw": raw, "threadId": thread_id}
            ).execute()
        except Exception as exc:
            raise MailError(f"Gmail send failed: {exc}") from exc
