"""Wire up either the demo fakes or the real clients behind the same interface."""

from dataclasses import dataclass
from datetime import date

from backend import demo
from backend.context_analyzer import ContextAnalyzer
from backend.email_reader import EmailReader
from backend.reply_generator import ReplyGenerator
from backend.scheduler import MeetingScheduler
from backend.simple_email_sender import GmailSender, SmtpSender
from backend.style_memory import LocalStore, PineconeStore, StyleMemory
from backend.translator import EmailTranslator


@dataclass
class Services:
    mailbox: object
    sender: object
    scheduler: MeetingScheduler
    analyzer: ContextAnalyzer
    generator: ReplyGenerator
    translator: EmailTranslator
    memory: StyleMemory
    me: str
    my_name: str
    memory_note: str


def _assemble(model, memory, mailbox, sender, scheduler, me, my_name, note):
    return Services(
        mailbox=mailbox, sender=sender, scheduler=scheduler,
        analyzer=ContextAnalyzer(model), generator=ReplyGenerator(model, memory),
        translator=EmailTranslator(model), memory=memory, me=me, my_name=my_name, memory_note=note,
    )


def demo_services(settings, today=None):
    today = today or date.today()
    scheduler = MeetingScheduler(demo.DemoCalendarService(today, settings.timezone), settings.timezone)
    return _assemble(
        demo.DemoModel(today), demo.style_memory(), demo.DemoMailbox(today), demo.DemoSender(),
        scheduler, demo.ME, demo.ME_NAME, "Four fictional past replies, kept in memory.",
    )


def _memory(settings, embedder):
    if settings.pinecone_api_key and settings.pinecone_index:
        try:
            store = PineconeStore.connect(settings.pinecone_api_key, settings.pinecone_index)
            return StyleMemory(store, embedder), f"Pinecone index '{settings.pinecone_index}'."
        except Exception as exc:  # optional service: fall back and say so
            note = f"Pinecone unavailable ({exc}). Using the local file."
    else:
        note = f"Local file data/{settings.memory_path.name}."
    return StyleMemory(LocalStore(settings.memory_path), embedder), note


def live_services(settings, credentials):
    from googleapiclient.discovery import build

    from backend.llm import GeminiEmbedder, chat_model

    model = chat_model(settings)
    memory, note = _memory(settings, GeminiEmbedder(settings))
    gmail = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    calendar = build("calendar", "v3", credentials=credentials, cache_discovery=False)
    mailbox = EmailReader(gmail)
    me = mailbox.address()
    if settings.smtp_username and settings.smtp_password:
        sender = SmtpSender(settings.smtp_server, settings.smtp_port,
                            settings.smtp_username, settings.smtp_password)
        from_address = settings.smtp_username
    else:
        sender, from_address = GmailSender(gmail), me
    return _assemble(model, memory, mailbox, sender, MeetingScheduler(calendar, settings.timezone),
                     from_address, me, note)
