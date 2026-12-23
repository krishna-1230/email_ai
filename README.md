# Contextual email assistant

A Streamlit app that reads a whole Gmail thread, works out what needs answering, and drafts a
formal, a casual and a direct reply. The drafts are written in your voice by showing the model
the most similar replies you have actually sent. Nothing is sent until you have seen the
recipient, subject and body and clicked **Send now**.

## Try it without any accounts

Needs Python 3.11 or newer.

```bash
python -m venv venv
venv\Scripts\activate          # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

This starts in **demo mode**: three fictional threads, four fictional past replies, an in-memory
calendar and a scripted stand-in for the model. The analysis and draft wording are written by
hand. Retrieval of past replies and the calendar logic are real code, and nothing leaves your
computer. To see the style memory work, edit a draft, send it, and draft that thread again.

## How it works

1. `backend/email_reader.py` reads threads from the Gmail API, including nested and HTML-only mail.
2. `backend/context_analyzer.py` asks Gemini, through a LangChain prompt and structured output,
   for a summary, key points, sentiment, tone, urgency and any meeting request.
3. `backend/style_memory.py` embeds the latest message and finds your three closest past replies.
4. `backend/reply_generator.py` gives the thread, the analysis and those replies to Gemini, which
   returns the three drafts.
5. You edit one and review it. `backend/simple_email_sender.py` sends it over SMTP, or through the
   Gmail API if SMTP is not configured, as a reply in the same thread.
6. The text you sent goes into the style memory. Raw drafts are never stored, and replies you
   edited rank slightly above replies you sent unchanged.

The memory is a local file (`data/style_memory.json`) unless Pinecone is configured. If a search
fails you still get drafts, with a warning that your past replies were not used.

The app can also translate a message, suggest free weekday slots between 09:00 and 17:00 for a
meeting request, and create, edit or cancel Google Calendar events.

## Live setup

1. In [Google Cloud Console](https://console.cloud.google.com/), enable the Gmail and Calendar
   APIs, create an OAuth client of type *Desktop app*, and save it as `credentials.json` in the
   project root (`credentials.json.sample` shows the shape). Add yourself as a test user.
2. Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/).
3. Copy `.env.example` to `.env`, set `APP_MODE=live` and `GEMINI_API_KEY`.
4. Optional: for Pinecone, set its key and index name. Use a cosine index and set
   `PINECONE_DIMENSIONS` to the index dimension.
5. Run `streamlit run app.py` and sign in. **Import my sent replies** seeds the style memory
   from your recent sent mail.

The default models are `gemini-3.8-flash` and `gemini-embedding-2`. Change them with
`GEMINI_MODEL` and `EMBEDDING_MODEL`. Replies stored under one embedding model are not searched
after switching to another; import them again.

## Tests

```bash
pytest
```

No network or credentials needed. Google, Pinecone and SMTP are replaced with fakes.

## Known limits

- Live mode has only been tested against fakes, not against real Gmail, Calendar, SMTP, Gemini or
  Pinecone accounts.
- There is no evaluation of draft quality or of how closely drafts match your style, and no
  measurement of time saved.
- In live mode your thread text and sent replies go to Google, and to Pinecone if you enable it.
- Email text is untrusted and could try to steer the model. Read a draft before sending it.
- Text only: attachments are ignored, and replies go to one recipient (no reply-all).
- Free-slot search looks at your primary calendar only, not the other attendees'.
- Single user, on your own machine. The server listens on localhost only.

## License

MIT. See `LICENSE`.
