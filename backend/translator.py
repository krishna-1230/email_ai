"""Translate one message with the chat model."""

from langdetect import DetectorFactory, LangDetectException, detect

from backend.errors import ModelError
from config.prompts import TRANSLATION_PROMPT

DetectorFactory.seed = 0  # langdetect is random by default

LANGUAGES = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
    "pt": "Portuguese", "ru": "Russian", "zh": "Chinese", "ja": "Japanese",
    "ko": "Korean", "ar": "Arabic", "hi": "Hindi",
}


def detect_language(text):
    try:
        return detect(text).split("-")[0]  # zh-cn and zh-tw are both "zh" here
    except LangDetectException:
        return ""


class EmailTranslator:
    def __init__(self, model):
        self.model = model

    def translate(self, text, target):
        """Return the translation, or None if the text is already in `target`."""
        if target not in LANGUAGES:
            raise ModelError(f"Unsupported language code {target!r}.")
        if not text.strip():
            raise ModelError("There is no text to translate.")
        if detect_language(text) == target:
            return None
        try:
            answer = (TRANSLATION_PROMPT | self.model).invoke({"language": LANGUAGES[target], "text": text})
            translated = str(answer.text).strip()
        except Exception as exc:
            raise ModelError(f"Translation failed: {type(exc).__name__}: {exc}") from exc
        if not translated:
            raise ModelError("The model returned an empty translation.")
        return translated
