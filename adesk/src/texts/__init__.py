from importlib import import_module
from string import Formatter

from ..storage.store_settings import ui_language
from ..storage.ui_locale import FALLBACK_UI_LANGUAGE, UI_LANGUAGES
from .release_messages import RELEASE_MESSAGES


def _load_catalog(language):
    messages = {}
    for suffix in ("", "_runtime", "_conversation", "_hub", "_remote"):
        name = f"{__name__}.{language}{suffix}"
        try:
            module = import_module(name)
        except ModuleNotFoundError as error:
            if error.name != name:
                raise
        else:
            messages.update(module.MESSAGES)
    messages.update(RELEASE_MESSAGES.get(language, {}))
    return messages


CATALOGS = {language: _load_catalog(language) for language in UI_LANGUAGES}


def message_arguments(template):
    return {field for _, field, _, _ in Formatter().parse(template) if field is not None}


def server_text(settings, key, /, **values):
    language = ui_language(settings)
    catalog = CATALOGS[language]
    if language not in ("ko", FALLBACK_UI_LANGUAGE) and key not in catalog:
        catalog = CATALOGS[FALLBACK_UI_LANGUAGE]
    template = catalog[key]
    expected = message_arguments(template)
    if expected != values.keys():
        raise TypeError(f"{key}: expected {sorted(expected)}, got {sorted(values)}")
    return template.format(**values)
