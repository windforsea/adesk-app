# -*- coding: utf-8 -*-
from __future__ import annotations

from .completion import CompletionMixin
from .prompting import PromptingMixin
from .starting import StartingMixin


class ConversationEngine(StartingMixin, PromptingMixin, CompletionMixin):
    pass
