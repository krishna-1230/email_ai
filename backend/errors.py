"""Errors whose message is safe and useful to show in the UI.

Every backend failure is raised as one of these. Nothing returns placeholder
text on failure, because placeholder text in a reply box can be sent.
"""


class AssistantError(Exception):
    pass


class ConfigError(AssistantError):
    pass


class ModelError(AssistantError):
    pass


class MailError(AssistantError):
    pass


class CalendarError(AssistantError):
    pass


class MemoryStoreError(AssistantError):
    pass
