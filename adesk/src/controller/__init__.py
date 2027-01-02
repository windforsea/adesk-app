from __future__ import annotations

from types import SimpleNamespace

from .cli_runs.listing import CliRunsPart
from .conversation.curation import ChatHistoryPart
from .conversation.discussion import ChatDiscussionPart
from .conversation.runs import ChatPart
from .core import ControllerCore
from .git.git_ops import GitPart
from .git.worktree_ops import WorktreePart
from .plan.board_report import PlanRecordsPart
from .plan.queue_run import PlanQueuePart
from .plan.review import PlanReviewPart
from .plan.step_start import PlanStepsPart
from .hub import HubPart
from .project.projects import ProjectsPart
from .project.rooms import RoomsPart
from .remote import RemotePart
from .settings.preferences import SettingsPart
from .shell.window_controls import WindowPart
from .task.directives import TaskReviewPart
from .task.execution import TaskExecutionPart
from .usage.usage_view import UsagePart


SCREEN_METHODS = (
    "get_state", "create_chat", "select_room", "reload_state", "resolve_older_state", "open_new_state",
    "window_minimize", "window_toggle_maximize", "window_close", "window_get_state", "window_start_resize",
    "window_start_move", "record_input_delays",
    "send_message", "preview_discussion_participants", "start_discussion", "stop_run", "stop_cli", "stop_managed_program", "resume_run",
    "add_attachment", "remove_attachment", "list_pending_attachments", "read_attachment", "attachment_path", "get_message_raw_text",
    "load_older_messages", "set_feed_anchor", "find_messages", "peek_room_view",
    "save_ui_prefs", "select_folder", "clear_context",
    "reject_proposal", "review_plan", "plan_viewer_action", "respond_session_recommendation",
    "review_task_report", "manage_plan", "list_plan_files",
    "cancel_held_instruction",
    "cancel_scheduled_call",
    "set_plan_file_policy", "delete_plan_file",
    "list_plan_sources", "read_plan_source", "get_plan_source",
    "save_report_section",
    "delete_message", "delete_room", "rename_room",
    "set_room_toggle", "set_room_recipient", "set_project_toggle", "set_room_archived",
    "list_project_chats", "create_project_chat", "select_project_chat", "delete_project", "init_project_git",
    "reorder_projects", "reorder_rooms",
    "get_ai_usage_snapshot", "open_external", "reveal_path", "save_text_scale", "save_agent_profile",
    "save_agent_card_order", "get_common_rules", "open_common_rules",
    "resolve_artifact", "read_artifact_image", "read_artifact_text", "check_artifacts",
    "get_cli_setup", "run_cli_setup",
    "get_push_status", "push_project", "pull_project", "get_project_map",
    "merge_to_base", "update_from_base", "branch_detail",
    "worktree_options", "worktree_create", "worktree_merge", "worktree_unlink",
    "worktree_relink", "worktree_cleanup", "worktree_reuse", "worktree_request_start", "worktree_request_cancel",
    "update_get_state", "update_start", "update_later",
    "hub_host", "hub_connect", "hub_reconnect", "hub_disconnect", "hub_stop_host",
    "hub_invite", "hub_new_code", "hub_set_region", "hub_get_state", "hub_prepare",
    "remote_get_state", "remote_set_enabled", "remote_new_code", "remote_new_pc_key", "remote_discard_pc_key",
    "remote_revoke_device",
    "remote_revoke_all", "remote_get_region", "remote_set_region", "remote_connect", "remote_open_target",
    "remote_remove_target", "remote_set_client_name", "remote_mark_seen",
)
APP_METHODS = (
    "save_settings", "close", "force_close",
    "update_begin_check", "update_take_result", "update_failed", "update_waiting",
    "peek_older_messages",
)


class LocalController:
    def __init__(self, store=None, runner=None, profiles=None):
        self.parts = SimpleNamespace()
        self.core = ControllerCore(self.parts, store=store, runner=runner, profiles=profiles)
        self.parts.git = GitPart(self.core, self.parts)
        self.parts.worktrees = WorktreePart(self.core, self.parts)
        self.parts.usage = UsagePart(self.core, self.parts)
        self.parts.window = WindowPart(self.core, self.parts)
        self.parts.settings = SettingsPart(self.core, self.parts)
        self.parts.cli_runs = CliRunsPart(self.core, self.parts)
        self.parts.projects = ProjectsPart(self.core, self.parts)
        self.parts.rooms = RoomsPart(self.core, self.parts)
        self.parts.plan_records = PlanRecordsPart(self.core, self.parts)
        self.parts.plan_queue = PlanQueuePart(self.core, self.parts)
        self.parts.plan_steps = PlanStepsPart(self.core, self.parts)
        self.parts.plan_review = PlanReviewPart(self.core, self.parts)
        self.parts.task_execution = TaskExecutionPart(self.core, self.parts)
        self.parts.usage.on_refresh = self.parts.task_execution.refresh_waiting_step_boundaries
        self.parts.usage.on_late_checks = self.parts.settings.refresh_agents
        self.parts.task_review = TaskReviewPart(self.core, self.parts)
        self.parts.chat = ChatPart(self.core, self.parts)
        self.parts.chat_discussion = ChatDiscussionPart(self.core, self.parts)
        self.parts.chat_history = ChatHistoryPart(self.core, self.parts)
        self.parts.hub = HubPart(self.core, self.parts)
        self.parts.remote = RemotePart(self.core, self.parts, self.parts.chat.receive_peer_message)
        self.core.start()
        self.core.loop.call_soon_threadsafe(self.parts.hub.schedule_startup)

    def hub_host(self, payload):
        return self.parts.hub.hub_host(payload)

    def hub_connect(self, payload):
        return self.parts.hub.hub_connect(payload)

    def hub_prepare(self, payload):
        return self.parts.hub.hub_prepare(payload)

    def hub_reconnect(self, room_id, updated_invite=None):
        return self.parts.hub.hub_reconnect(room_id, updated_invite)

    def hub_disconnect(self, room_id):
        return self.parts.hub.hub_disconnect(room_id)

    def hub_stop_host(self, room_id):
        return self.parts.hub.hub_stop_host(room_id)

    def hub_invite(self, room_id):
        return self.parts.hub.hub_invite(room_id)

    def hub_new_code(self, room_id):
        return self.parts.hub.hub_new_code(room_id)

    def hub_set_region(self, room_id, region):
        return self.parts.hub.hub_set_region(room_id, region)

    def hub_get_state(self):
        return self.parts.hub.hub_get_state()

    def remote_get_state(self):
        return self.parts.remote.remote_get_state()

    def remote_set_enabled(self, enabled):
        return self.parts.remote.remote_set_enabled(enabled)

    def remote_new_code(self):
        return self.parts.remote.remote_new_code()

    def remote_new_pc_key(self):
        return self.parts.remote.remote_new_pc_key()

    def remote_discard_pc_key(self):
        return self.parts.remote.remote_discard_pc_key()

    def remote_revoke_device(self, device_id):
        return self.parts.remote.remote_revoke_device(device_id)

    def remote_revoke_all(self):
        return self.parts.remote.remote_revoke_all()

    def remote_get_region(self):
        return self.parts.remote.remote_get_region()

    def remote_set_region(self, region):
        return self.parts.remote.remote_set_region(region)

    def remote_connect(self, invite):
        return self.parts.remote.remote_connect(invite)

    def remote_open_target(self, target_id):
        return self.parts.remote.remote_open_target(target_id)

    def remote_remove_target(self, target_id):
        return self.parts.remote.remote_remove_target(target_id)

    def remote_set_client_name(self, name):
        return self.parts.remote.remote_set_client_name(name)

    def remote_mark_seen(self, room_id):
        return self.parts.remote.remote_mark_seen(room_id)

    def peek_older_messages(self, scope):
        return self.parts.chat_history.peek_older_messages(scope)

    def get_state(self):
        return self.core.get_state()

    def open_new_state(self, token):
        return self.core.open_new_state(token)

    def reload_state(self):
        return self.core.reload_state()

    def resolve_older_state(self, token, choice):
        return self.core.resolve_older_state(token, choice)

    def get_push_status(self, fetch=False):
        return self.parts.git.get_push_status(fetch)

    def merge_to_base(self):
        return self.parts.git.merge_to_base()

    def update_from_base(self):
        return self.parts.git.update_from_base()

    def branch_detail(self, payload):
        return self.parts.git.branch_detail(payload)

    def worktree_options(self, payload):
        return self.parts.worktrees.worktree_options(payload)

    def worktree_create(self, payload):
        return self.parts.worktrees.worktree_create(payload)

    def worktree_merge(self, payload):
        return self.parts.worktrees.worktree_merge(payload)

    def worktree_unlink(self, payload):
        return self.parts.worktrees.worktree_unlink(payload)

    def worktree_relink(self, payload):
        return self.parts.worktrees.worktree_relink(payload)

    def worktree_cleanup(self, payload):
        return self.parts.worktrees.worktree_cleanup(payload)

    def worktree_reuse(self, payload):
        return self.parts.worktrees.worktree_reuse(payload)

    def push_project(self, project_root=None):
        return self.parts.git.push_project(project_root)

    def pull_project(self, project_root=None):
        return self.parts.git.pull_project(project_root)

    def get_ai_usage_snapshot(self, payload=None):
        return self.parts.usage.get_ai_usage_snapshot(payload)

    def save_settings(self, payload):
        return self.parts.settings.save_settings(payload)

    def get_common_rules(self):
        return self.parts.settings.get_common_rules()

    def open_common_rules(self):
        return self.parts.settings.open_common_rules()

    def save_report_section(self, key, opened):
        return self.parts.settings.save_report_section(key, opened)

    def get_cli_setup(self, refresh=False):
        return self.parts.settings.get_cli_setup(refresh)

    def run_cli_setup(self, name):
        return self.parts.settings.run_cli_setup(name)

    def save_text_scale(self, value):
        return self.parts.settings.save_text_scale(value)

    def save_agent_card_order(self, order):
        return self.parts.settings.save_agent_card_order(order)

    def save_agent_profile(self, identity, model, effort, card=None):
        return self.parts.settings.save_agent_profile(identity, model, effort, card)

    def save_ui_prefs(self, prefs):
        return self.parts.settings.save_ui_prefs(prefs)

    def select_folder(self):
        return self.parts.settings.select_folder()

    def open_external(self, url):
        return self.parts.settings.open_external(url)

    def reveal_path(self, path):
        return self.parts.settings.reveal_path(path)

    def resolve_artifact(self, payload):
        return self.parts.settings.resolve_artifact(payload)

    def read_artifact_image(self, payload):
        return self.parts.settings.read_artifact_image(payload)

    def read_artifact_text(self, payload):
        return self.parts.settings.read_artifact_text(payload)

    def check_artifacts(self, payload):
        return self.parts.settings.check_artifacts(payload)

    def add_attachment(self, payload):
        return self.parts.rooms.add_attachment(payload)

    def cancel_held_instruction(self, message_id):
        return self.parts.rooms.cancel_held_instruction(message_id)

    def cancel_scheduled_call(self, room_id, schedule_id):
        return self.parts.chat.cancel_scheduled_call(room_id, schedule_id)

    def create_chat(self, payload=None):
        return self.parts.rooms.create_chat(payload)

    def create_project_chat(self, payload):
        return self.parts.projects.create_project_chat(payload)

    def delete_project(self, project_root, delete_all=False):
        return self.parts.projects.delete_project(project_root, delete_all)

    def delete_room(self, room_id, confirm=False, project_root=None):
        return self.parts.rooms.delete_room(room_id, confirm, project_root)

    def get_project_map(self, known_version=None):
        return self.parts.projects.get_project_map(known_version)

    def init_project_git(self, project_root):
        return self.parts.projects.init_project_git(project_root)

    def list_pending_attachments(self, room_id):
        return self.parts.rooms.list_pending_attachments(room_id)

    def list_project_chats(self, refresh_git_roots=None):
        return self.parts.projects.list_project_chats(refresh_git_roots)

    def attachment_path(self, room_id, attachment_id):
        return self.parts.rooms.attachment_path(room_id, attachment_id)

    def read_attachment(self, room_id, attachment_id):
        return self.parts.rooms.read_attachment(room_id, attachment_id)

    def remove_attachment(self, attachment_id):
        return self.parts.rooms.remove_attachment(attachment_id)

    def rename_room(self, room_id, title, project_root=None):
        return self.parts.rooms.rename_room(room_id, title, project_root)

    def reorder_projects(self, roots):
        return self.parts.projects.reorder_projects(roots)

    def reorder_rooms(self, project_root, room_ids):
        return self.parts.rooms.reorder_rooms(project_root, room_ids)

    def select_project_chat(self, payload):
        return self.parts.projects.select_project_chat(payload)

    def select_room(self, room_id):
        return self.parts.rooms.select_room(room_id)

    def set_project_toggle(self, project_root, key, value):
        return self.parts.projects.set_project_toggle(project_root, key, value)

    def set_room_archived(self, room_id, archived, project_root=None):
        return self.parts.rooms.set_room_archived(room_id, archived, project_root)

    def set_room_recipient(self, room_id, recipient):
        return self.parts.rooms.set_room_recipient(room_id, recipient)

    def set_room_toggle(self, room_id, key, value):
        return self.parts.rooms.set_room_toggle(room_id, key, value)

    def delete_plan_file(self, relative):
        return self.parts.plan_records.delete_plan_file(relative)

    def get_plan_source(self, proposal_id):
        return self.parts.plan_records.get_plan_source(proposal_id)

    def list_plan_files(self, include_git=True, selected_path=None):
        return self.parts.plan_records.list_plan_files(include_git, selected_path)

    def list_plan_sources(self, cursor=None, limit=50, include_closed=False):
        return self.parts.plan_records.list_plan_sources(cursor, limit, include_closed)

    def manage_plan(self, proposal_id, approval_id, action):
        return self.parts.plan_records.manage_plan(proposal_id, approval_id, action)

    def read_plan_source(self, source, cursor=None, limit=16000):
        return self.parts.plan_records.read_plan_source(source, cursor, limit)

    def review_plan(self, proposal_id, action, values=None):
        return self.parts.plan_review.review_plan(proposal_id, action, values)

    def plan_viewer_action(self, plan_path, action):
        return self.parts.plan_review.plan_viewer_action(plan_path, action)

    def review_task_report(self, message_id, approval_id, action, values=None):
        return self.parts.plan_records.review_task_report(message_id, approval_id, action, values)

    def set_plan_file_policy(self, retain, source):
        return self.parts.plan_records.set_plan_file_policy(retain, source)

    def reject_proposal(self, proposal_id):
        return self.parts.task_execution.reject_proposal(proposal_id)

    def clear_context(self, room_id, agent_id):
        return self.parts.chat.clear_context(room_id, agent_id)

    def delete_message(self, message_id):
        return self.parts.chat_history.delete_message(message_id)

    def get_message_raw_text(self, message_id):
        return self.parts.chat_history.get_message_raw_text(message_id)

    def peek_room_view(self, payload):
        return self.parts.chat_history.peek_room_view(payload)

    def load_older_messages(self, scope=None):
        return self.parts.chat_history.load_older_messages(scope)

    def find_messages(self, scope, query=""):
        return self.parts.chat_history.find_messages(scope, query)

    def set_feed_anchor(self, payload):
        return self.parts.chat_history.set_feed_anchor(payload)

    def preview_discussion_participants(self, payload):
        return self.parts.chat_discussion.preview_discussion_participants(payload)

    def respond_session_recommendation(self, message_id, choice):
        return self.parts.chat.respond_session_recommendation(message_id, choice)

    def resume_run(self, run_id):
        return self.parts.chat.resume_run(run_id)

    def send_message(self, payload):
        return self.parts.chat.send_message(payload)

    def start_discussion(self, payload):
        return self.parts.chat_discussion.start_discussion(payload)

    def worktree_request_start(self, payload):
        return self.parts.chat.worktree_request_start(payload)

    def worktree_request_cancel(self, payload):
        return self.parts.chat.worktree_request_cancel(payload)

    def stop_run(self, run_id):
        return self.parts.chat.stop_run(run_id)

    def stop_cli(self, request_id, item_id=None):
        return self.parts.cli_runs.stop_cli(request_id, item_id)

    def stop_managed_program(self, program_id):
        return self.parts.cli_runs.stop_managed_program(program_id)

    def close(self):
        return self.parts.window.close()

    def force_close(self):
        return self.parts.window.force_close()

    def update_begin_check(self, product, base=None):
        return self.parts.window.update_begin_check(product, base)

    def update_failed(self, reason):
        return self.parts.window.update_failed(reason)

    def update_get_state(self):
        return self.parts.window.update_get_state()

    def update_later(self):
        return self.parts.window.update_later()

    def update_start(self):
        return self.parts.window.update_start()

    def update_take_result(self, product):
        return self.parts.window.update_take_result(product)

    def update_waiting(self, blockers):
        return self.parts.window.update_waiting(blockers)

    def record_input_delays(self, items):
        return self.parts.window.record_input_delays(items)

    def window_close(self):
        return self.parts.window.window_close()

    def window_get_state(self):
        return self.parts.window.window_get_state()

    def window_minimize(self):
        return self.parts.window.window_minimize()

    def window_start_move(self):
        return self.parts.window.window_start_move()

    def window_start_resize(self, direction):
        return self.parts.window.window_start_resize(direction)

    def window_toggle_maximize(self):
        return self.parts.window.window_toggle_maximize()


__all__ = ["APP_METHODS", "LocalController", "SCREEN_METHODS"]
