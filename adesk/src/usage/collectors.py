# -*- coding: utf-8 -*-
from __future__ import annotations


from .collect_codex import CodexCollectorMixin
from .collect_claude import ClaudeCollectorMixin, _get_executable_signature
from .collect_antigravity import AntigravityCollectorMixin
from .collect_grok import GrokCollectorMixin


class CollectorsMixin(CodexCollectorMixin, ClaudeCollectorMixin, AntigravityCollectorMixin,
                      GrokCollectorMixin):
    pass
