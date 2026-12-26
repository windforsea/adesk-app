MESSAGES = {
    "hub_local_project": "이 컴퓨터에는 공용 방을 만들 수 없습니다. 프로젝트에서 하세요",
    "hub_room_exists": "이 프로젝트에는 이미 공용 방({name})이 있습니다",
    "hub_rename_forbidden": "공용 방 이름은 바꿀 수 없습니다",
    "hub_remote_missing": "원격 저장소가 있는 프로젝트에서만 공용 방을 열 수 있습니다",
    "hub_base_missing": "원격 기본 브랜치를 찾을 수 없습니다",
    "hub_tailcat_hash": "내려받은 Tailcat 파일이 확인값과 다릅니다. 다시 시도하세요",
    "hub_tailcat_download_failed": "Tailcat을 내려받거나 압축을 풀지 못했습니다. 다시 시도하세요",
    "hub_tailcat_missing": "이 OS용 Tailcat을 찾을 수 없습니다. Tailcat을 설치한 뒤 다시 하세요(macOS: brew install tailcat)",
    "hub_tailcat_start_failed": "Tailcat을 시작하지 못했습니다: {detail}",
    "hub_tailcat_blocked": "Windows 보안이 Tailcat을 격리했습니다. 보호 기록에서 허용한 뒤 다시 시도하세요.",
    "hub_tailcat_notice_title": "ADesk 연결 도구(Tailcat)",
    "hub_tailcat_first_run": (
        "공용 방과 원격 접속은 Tailscale 공식 릴리스에서 Tailcat(BSD-3-Clause)을 내려받아 씁니다. "
        "ADesk는 받은 파일이 공식 파일과 같은지 SHA-256으로 확인했습니다. "
        "이 파일에는 디지털 서명이 없어, 처음 실행할 때 Windows 보안이 위협으로 잘못 진단할 수 있습니다. "
        "진단되면 Windows 보안 → 바이러스 및 위협 방지 → 보호 기록에서 Tailcat 항목을 허용한 뒤 다시 시도하세요."
    ),
    "hub_tailcat_blocked_notice": (
        "Windows 보안이 tailcat.exe를 위협으로 진단해 격리했습니다. "
        "이 파일은 Tailscale 공식 릴리스의 Tailcat(BSD-3-Clause)이고, ADesk가 SHA-256으로 공식 파일과 같은지 확인했습니다. "
        "서명이 없어 잘못 진단됐을 수 있습니다. "
        "쓰려면 Windows 보안 → 바이러스 및 위협 방지 → 보호 기록에서 해당 항목을 허용한 뒤 다시 시도하세요."
    ),
    "hub_tailcat_no_output": "출력 없음",
    "hub_tailcat_region_lookup_failed": "Tailcat 중계 리전 정보를 읽지 못했습니다.",
    "hub_tailcat_region_change_failed": "Tailcat 중계 리전 변경을 완료하지 못했습니다.",
    "hub_port_unavailable": "포트 {port}을 열 수 없습니다. 다른 프로그램이 쓰고 있을 수 있습니다. 설정 hub_port를 바꾸세요",
    "hub_invalid_invite": "초대 문자열 형식이 맞지 않습니다",
    "hub_version_mismatch": "호스트와 ADesk 버전이 다릅니다(호스트 규약 {host} · 내 규약 {local}). 같은 버전으로 맞추세요",
    "hub_auth_failed": "초대 코드가 맞지 않습니다",
    "hub_repo_mismatch": "호스트와 다른 저장소입니다. 같은 저장소에서 참가하거나 새 폴더로 클론하세요",
    "hub_protocol_invalid": "공용 방에서 처리할 수 없는 데이터를 받았습니다",
    "hub_delete_forbidden": "이 PC에서 보낸 메시지만 지울 수 있습니다",
    "hub_code_in_use": "다른 공용 방에서 이 초대 코드를 쓰고 있습니다",
    "hub_already_connected": "이미 공용 방에 연결되어 있습니다",
    "hub_message_truncated": "(이하 생략: 원문은 보낸 PC에 있음)",
    "hub_branch_exists": "이미 있는 브랜치입니다. 다른 이름을 넣거나, 그 브랜치로 바꾼 뒤 다시 하세요",
    "hub_branch_invalid": "쓸 수 없는 브랜치 이름입니다",
    "hub_disconnect_before_delete": "먼저 공용 방 닫기 또는 연결 끊기를 하세요",
    "hub_worktree_dirty": "기준 폴더에 수정이 있어 갱신하지 않았습니다: {path}",
    "hub_worktree_missing": "기준 폴더가 없습니다. 연결을 다시 하세요",
    "hub_disconnected": "연결 끊김 · 다시 연결하세요",
    "hub_reconnecting": "연결 끊김 · 다시 연결하는 중입니다",
    "hub_reconnect_failed": "호스트에 연결하지 못했습니다. 호스트 PC가 켜져 있는지 확인하고, 계속 실패하면 호스트에게 새 초대 문자열을 받으세요",
    "hub_join_mode_invalid": "참가 방식을 선택하세요",
    "hub_clone_folder_invalid": "새 폴더 이름을 입력하세요",
    "hub_role_required": "이 공용 방에서는 이 동작을 사용할 수 없습니다",
    "hub_worktree_kept": "기준 폴더에 변경 사항이 있어 보존했습니다: {path}",
    "hub_worktree_remove_failed": "기준 폴더를 정리하지 못했습니다: {path}",
    "hub_ai_running": "내 AI가 이 방에서 실행 중입니다. 끝난 뒤 끊으세요",
    "hub_clone_auth_failed": "터미널이나 IDE에서 이 저장소에 한 번 로그인한 뒤 다시 하세요",
    "hub_clone_target_occupied": "클론 대상 폴더가 비어 있지 않습니다. 빈 폴더를 고르세요. {path}",
    "hub_clone_failed": "저장소를 클론하지 못했습니다. 원격 주소와 대상 폴더를 확인하세요. {path}",
    "hub_worktree_path_occupied": "기준 폴더를 만들 자리가 없습니다. 폴더를 확인하세요. {path}",
    "hub_merge_room_required": "이 프로젝트에서 공용 방을 먼저 열거나 참가하세요",
    "hub_branch_unavailable": "이 참가자의 브랜치 상태를 아직 받지 못했습니다",
    "hub_merge_on_base": "기준 브랜치에서는 합칠 수 없습니다",
    "hub_merge_dirty": "커밋하지 않은 변경이 있습니다. 커밋한 뒤 합치세요",
    "hub_merge_task_running": "구현 작업이 끝난 뒤 합치세요",
    "hub_branch_unpushed": "아직 원격에 올리지 않은 브랜치입니다",
}
