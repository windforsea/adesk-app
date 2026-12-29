from ...cli_runner import claude_api_billing
from ...conversation.basics import find_request
from ...identity import canonical_ai
from ...storage.store_settings import state_settings
from .. import state_edit


async def prepare_request(controller, request, settings=None):
    if canonical_ai(request["agent_id"]) != "Claude":
        return
    if settings is None:
        settings = state_settings(controller.state)
    billing = (claude_api_billing.decide_billing(settings, await controller.parts.task_execution.read_executor_usage(settings))
               if claude_api_billing.enabled(settings) else None)
    if billing is None:
        request.pop("billing", None)
    else:
        request["billing"] = billing


async def publish_request(controller, request):
    def differs(state):
        saved = find_request(state, request["id"])
        return saved is not None and saved.get("billing") != request.get("billing")

    def change(candidate):
        saved = find_request(candidate, request["id"])
        if saved is None or saved.get("billing") == request.get("billing"):
            return state_edit.SKIP
        if "billing" in request:
            saved["billing"] = request["billing"]
        else:
            saved.pop("billing", None)

    await state_edit.edit_async(controller.core, change, rooms=[request["room_id"]], needed=differs)
