"""Read threads and sent mail from the Gmail API."""

import base64
import html
import re
from email.utils import parseaddr

from backend.errors import MailError


def _decode(part):
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    content_type = next(
        (h["value"] for h in part.get("headers", []) if h["name"].lower() == "content-type"), ""
    )
    match = re.search(r'charset="?([\w.:-]+)', content_type, re.I)
    try:
        return raw.decode(match.group(1) if match else "utf-8", errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _find(payload, mime_type):
    """Depth-first search: real mail nests text/plain inside several multiparts."""
    if payload.get("filename"):
        return ""
    if payload.get("mimeType", "text/plain") == mime_type:
        return _decode(payload)
    for part in payload.get("parts", []):
        text = _find(part, mime_type)
        if text:
            return text
    return ""


def message_body(payload):
    text = _find(payload, "text/plain")
    if not text:
        markup = _find(payload, "text/html")
        markup = re.sub(r"(?is)<(script|style).*?</\1>", "", markup)
        markup = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", markup)
        text = html.unescape(re.sub(r"<[^>]+>", "", markup))
    return text.replace("\r\n", "\n").strip()


def strip_quoted(body):
    """Keep only what the sender typed, not the history quoted below it."""
    body = re.split(r"(?m)^(?:On .{0,200}(?:\n.{0,100})?wrote:\s*$|-{3,} ?Original Message|>)", body)[0]
    return body.strip()


def parse_message(message):
    payload = message["payload"]
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    return {
        "id": message["id"],
        "subject": headers.get("subject", "(no subject)"),
        "sender": headers.get("from", ""),
        "to": headers.get("to", ""),
        "reply_to": headers.get("reply-to", ""),
        "date": headers.get("date", ""),
        "message_id": headers.get("message-id", ""),
        "references": headers.get("references", ""),
        "body": message_body(payload),
    }


def reply_recipient(thread, me):
    """Who a reply goes to. If the last message is our own, it goes to whom we wrote."""
    latest = thread["messages"][-1]
    sender = parseaddr(latest["sender"])[1]
    if sender.lower() == me.lower():
        return parseaddr(latest.get("to", ""))[1]
    return parseaddr(latest.get("reply_to", ""))[1] or sender


class EmailReader:
    def __init__(self, service):
        self.service = service
        self._address = None

    def _call(self, what, request):
        try:
            return request.execute()
        except Exception as exc:  # HttpError, socket and auth errors alike
            raise MailError(f"Gmail could not {what}: {exc}") from exc

    def address(self):
        if self._address is None:
            profile = self._call("read your profile", self.service.users().getProfile(userId="me"))
            self._address = profile["emailAddress"]
        return self._address

    def get_threads(self, max_results=10):
        api = self.service.users().threads()
        listing = self._call("list threads", api.list(userId="me", maxResults=max_results))
        threads = []
        for item in listing.get("threads", []):
            data = self._call("open a thread", api.get(userId="me", id=item["id"], format="full"))
            messages = [parse_message(m) for m in data.get("messages", [])
                        if "DRAFT" not in m.get("labelIds", [])]
            if messages:
                threads.append({"thread_id": item["id"], "messages": messages})
        return threads

    def sent_replies(self, max_results=50):
        """The user's own recent replies, used to seed the style memory."""
        api = self.service.users().messages()
        listing = self._call("list sent mail", api.list(userId="me", q="in:sent subject:re", maxResults=max_results))
        replies = []
        for item in listing.get("messages", []):
            message = parse_message(self._call("open a message", api.get(userId="me", id=item["id"], format="full")))
            text = strip_quoted(message["body"])
            if text:
                replies.append({"reply": text, "subject": message["subject"]})
        return replies
