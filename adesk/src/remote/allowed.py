from __future__ import annotations

READ_METHODS = (
    "get_state", "list_project_chats", "get_project_map", "get_ai_usage_snapshot", "list_plan_sources",
    "read_plan_source", "get_plan_source", "get_message_raw_text", "load_older_messages",
    "list_pending_attachments", "read_attachment", "get_push_status", "resolve_artifact", "check_artifacts",
    "read_artifact_text",
)
ACTION_METHODS = (
    "send_message", "select_room", "select_project_chat", "review_plan", "reject_proposal", "stop_run",
    "review_task_report", "respond_session_recommendation", "set_room_recipient", "stop_cli",
    "create_project_chat", "set_room_toggle", "push_project", "pull_project", "save_agent_profile",
    "add_attachment", "remove_attachment", "clear_context", "resume_run",
)
ALLOWED_METHODS = READ_METHODS + ACTION_METHODS
