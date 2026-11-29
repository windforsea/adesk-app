from __future__ import annotations

from typing import Literal, TypedDict


DEFAULT_INTERRUPT_TIMEOUT_SECONDS = 5.0
DEFAULT_POST_INTERRUPT_TIMEOUT_SECONDS = 30.0


def interrupt_grace(runner, request):
    return 0.0 if request.get("stopped_by_user") else runner.post_interrupt_timeout


class DeliveryResult(TypedDict):
    status: Literal["same_turn", "next_turn", "queued"]
    reason: str
    delivery_id: str | None


class InterruptResult(TypedDict):
    interrupted: bool
    reason: str


class LiveInputMixin:
    interrupt_timeout = DEFAULT_INTERRUPT_TIMEOUT_SECONDS
    post_interrupt_timeout = DEFAULT_POST_INTERRUPT_TIMEOUT_SECONDS

    def live_input_mode(self, request_id: str) -> str:
        live = self._active_processes.get(request_id, {}).get("live_input")
        return getattr(live, "input_mode", "")

    def live_input_unavailable(self, request_id: str) -> str:
        live = self._active_processes.get(request_id, {}).get("live_input")
        if live is None:
            return "process_ended"
        try:
            return live.unavailable()
        except Exception:
            return "process_ended"

    async def deliver(self, request_id: str, text: str, attachments: list[dict]) -> DeliveryResult:
        live = self._active_processes.get(request_id, {}).get("live_input")
        if live is not None:
            if live.request.get("stopped_by_user"):
                return dict(status="queued", reason="stopped_by_user", delivery_id=None)
            return await live.deliver(text, attachments)
        return dict(status="queued", reason="unsupported", delivery_id=None)

    async def interrupt(self, request_id: str, *, stop: bool = False) -> InterruptResult:
        live = self._active_processes.get(request_id, {}).get("live_input")
        if live is not None:
            if stop:
                live.request["stopped_by_user"] = True
            return await live.interrupt()
        return dict(interrupted=False, reason="unsupported")

    async def close_input(self, request_id: str) -> bool:
        live = self._active_processes.get(request_id, {}).get("live_input")
        close = getattr(live, "close_input", None)
        if callable(close):
            await close()
            return True
        return False
