MESSAGES = {
    "hub_reconnect_failed": "Could not connect to the host. Check that the host PC is on. If it keeps failing, ask the host for a new invitation.",
    "hub_join_mode_invalid": "Choose how to join the room",
    "hub_clone_folder_invalid": "Enter a name for the new folder",
    "hub_role_required": "This action is unavailable for this hub room",
    "hub_worktree_kept": "The base worktree has changes and was kept: {path}",
    "hub_worktree_remove_failed": "Could not remove the base worktree: {path}",
    "hub_local_project": "Open a project to create a shared room",
    "hub_room_exists": "This project already has a shared room ({name})",
    "hub_rename_forbidden": "You cannot rename a shared room",
    "hub_remote_missing": "A project needs a remote repository to open a shared room",
    "hub_base_missing": "The remote default branch could not be found",
    "hub_tailcat_download_progress": "Downloading Tailcat ({percent}%)",
    "hub_tailcat_hash": "The Tailcat download checksum does not match. Try again",
    "hub_tailcat_download_failed": "Tailcat could not be downloaded or extracted. Try again",
    "hub_tailcat_missing": "Tailcat could not be found for this OS. Install Tailcat and try again (macOS: brew install tailcat)",
    "hub_tailcat_start_failed": "Tailcat could not start: {detail}",
    "hub_tailcat_blocked": "Windows Security quarantined Tailcat. Allow it in Protection history and try again.",
    "hub_tailcat_notice_title": "ADesk shared room",
    "hub_tailcat_first_run": (
        "Shared rooms use Tailcat (BSD-3-Clause) from the official Tailscale release. "
        "ADesk verified the downloaded file against the official SHA-256 checksum. "
        "The file is unsigned, so Windows Security may mistake it for a threat when it first runs. "
        "If this happens, open Windows Security → Virus & threat protection → Protection history. "
        "Allow the Tailcat item and try again."
    ),
    "hub_tailcat_blocked_notice": (
        "Windows Security flagged tailcat.exe as a threat and quarantined it. "
        "This is Tailcat (BSD-3-Clause) from the official Tailscale release. "
        "ADesk verified the file against the official SHA-256 checksum. "
        "Windows Security may have flagged the file because it is unsigned. "
        "To use it, open Windows Security → Virus & threat protection → Protection history. "
        "Allow the Tailcat item and try again."
    ),
    "hub_tailcat_no_output": "No output",
    "hub_port_unavailable": "Port {port} could not be opened. Another program may be using it. Change hub_port in settings",
    "hub_invalid_invite": "The invitation string has an invalid format",
    "hub_version_mismatch": "The host and your ADesk use different protocol versions ({host} and {local}). Use the same version",
    "hub_auth_failed": "The invitation code is incorrect",
    "hub_repo_mismatch": "This repository differs from the host repository. Join from the same repository or clone it into a new folder",
    "hub_protocol_invalid": "The shared room received invalid data",
    "hub_delete_forbidden": "You can only delete messages sent from this PC",
    "hub_code_in_use": "Another shared room is using this invitation code",
    "hub_already_connected": "You are already connected to a shared room",
    "hub_message_truncated": "(Text omitted. The original is on the sender's PC)",
    "hub_branch_exists": "This branch already exists. Enter another name, or switch to that branch and try again",
    "hub_branch_invalid": "The branch name is invalid",
    "hub_disconnect_before_delete": "Close the shared room or disconnect first",
    "hub_worktree_dirty": "The base folder has changes and could not be updated: {path}",
    "hub_worktree_missing": "The base folder is missing. Reconnect to the room",
    "hub_disconnected": "Disconnected. Reconnect to the room",
    "hub_reconnecting": "Disconnected. Reconnecting",
    "hub_ai_running": "Your AI is running in this room. Wait for it to finish before disconnecting",
    "hub_clone_auth_failed": "Sign in to this repository from a terminal or IDE, then try again",
    "hub_clone_target_occupied": "Choose an empty folder for the clone. {path}",
    "hub_clone_failed": "Could not clone the repository. Check the remote URL and target folder. {path}",
    "hub_worktree_path_occupied": "There is no available location for the base folder. Check the folder. {path}",
    "hub_merge_room_required": "Open or join a shared room in this project first",
    "hub_branch_unavailable": "This participant's branch status is unavailable",
    "hub_merge_on_base": "You cannot merge from the base branch",
    "hub_merge_dirty": "Commit your changes before merging",
    "hub_merge_task_running": "Wait for the implementation task to finish before merging",
    "hub_branch_unpushed": "This branch has yet to be pushed to the remote",
    "hub_path_direct": "Direct",
    "hub_path_relay": "Relay (limited speed)",
    "hub_path_unknown": "Checking",
    "hub_message_unsent": "Unsent",
    "hub_attachment_missing": "(Original missing)",
    "hub_attachment_receiving": "Receiving",
    "hub_attachment_failed": "Receipt failed",
}
