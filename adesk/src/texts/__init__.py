from string import Formatter

from ..storage.store_settings import ui_language
from . import en, en_conversation, en_runtime, ko, ko_conversation, ko_runtime
from .release_messages import RELEASE_MESSAGES

CATALOGS = {
    "ko": {**ko.MESSAGES, **ko_runtime.MESSAGES, **ko_conversation.MESSAGES, **RELEASE_MESSAGES["ko"]},
    "en": {**en.MESSAGES, **en_runtime.MESSAGES, **en_conversation.MESSAGES, **RELEASE_MESSAGES["en"]},
}


def message_arguments(template):
    return {field for _, field, _, _ in Formatter().parse(template) if field is not None}


def server_text(settings, key, /, **values):
    template = CATALOGS[ui_language(settings)][key]
    expected = message_arguments(template)
    if expected != values.keys():
        raise TypeError(f"{key}: expected {sorted(expected)}, got {sorted(values)}")
    return template.format(**values)
