"""Google OAuth for Gmail and Calendar."""

import pickle
from pathlib import Path

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow

from backend.errors import MailError

ROOT = Path(__file__).resolve().parent.parent
TOKEN_PATH = ROOT / "token.pickle"
CLIENT_PATH = ROOT / "credentials.json"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.events",
]


def _save(creds):
    with open(TOKEN_PATH, "wb") as handle:
        pickle.dump(creds, handle)


def load_credentials():
    """Return usable saved credentials, or None if the user has to sign in."""
    if not TOKEN_PATH.exists():
        return None
    try:
        # The pickle is written only by this module, into the project folder.
        with open(TOKEN_PATH, "rb") as handle:
            creds = pickle.load(handle)
        if set(SCOPES) - set(creds.scopes or []):
            return None
        if creds.valid:
            return creds
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            _save(creds)
            return creds
    except (pickle.UnpicklingError, EOFError, AttributeError, GoogleAuthError):
        return None
    return None


def sign_in():
    """Run the browser consent flow and remember the result."""
    if not CLIENT_PATH.exists():
        raise MailError("credentials.json is missing. See 'Live setup' in the README.")
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_PATH), SCOPES)
        creds = flow.run_local_server(port=0)
    except Exception as exc:  # the flow raises unrelated types for bad files and denials
        raise MailError(f"Google sign-in failed: {exc}") from exc
    _save(creds)
    return creds


def sign_out():
    TOKEN_PATH.unlink(missing_ok=True)
