MESSAGES = {
    "hub_local_project": "无法在此电脑上创建共享房间。请在项目中操作。",
    "hub_room_exists": "此项目已存在共享房间（{name}）。",
    "hub_rename_forbidden": "无法修改共享房间名称。",
    "hub_remote_missing": "仅可在关联了远程仓库的项目中打开共享房间。",
    "hub_base_missing": "未找到远程基础分支。",
    "hub_tailcat_hash": "下载的 Tailcat 文件校验值不匹配。请重试。",
    "hub_tailcat_download_failed": "无法下载或解压 Tailcat。请重试。",
    "hub_tailcat_missing": "未找到适用于此操作系统的 Tailcat。请安装 Tailcat 后重试（macOS：brew install tailcat）。",
    "hub_tailcat_start_failed": "无法启动 Tailcat：{detail}",
    "hub_tailcat_blocked": "Windows 安全中心已隔离 Tailcat。请在保护历史记录中允许后重试。",
    "hub_tailcat_notice_title": "ADesk 连接工具（Tailcat）",
    "hub_tailcat_first_run": (
        "共享房间与远程访问使用来自 Tailscale 官方发布的 Tailcat（BSD-3-Clause）。"
        "ADesk 已通过 SHA-256 校验下载文件与官方文件一致。"
        "由于该文件未进行数字签名，首次运行时 Windows 安全中心可能将其误判为威胁。"
        "如被拦截，请在 Windows 安全中心 → 病毒和威胁防护 → 保护历史记录中允许 Tailcat 项后重试。"
    ),
    "hub_tailcat_blocked_notice": (
        "Windows 安全中心已将 tailcat.exe 判定为威胁并隔离。"
        "该文件是来自 Tailscale 官方发布的 Tailcat（BSD-3-Clause），ADesk 已通过 SHA-256 校验其与官方文件一致。"
        "由于缺少数字签名，可能被误报。"
        "如需使用，请在 Windows 安全中心 → 病毒和威胁防护 → 保护历史记录中允许该项后重试。"
    ),
    "hub_tailcat_no_output": "无输出",
    "hub_tailcat_region_lookup_failed": "无法读取 Tailcat 中继区域信息。",
    "hub_tailcat_region_change_failed": "无法完成 Tailcat 中继区域切换。",
    "hub_port_unavailable": "无法打开端口 {port}，可能已被其他程序占用。请在设置中修改 hub_port。",
    "hub_invalid_invite": "邀请字符串格式不正确。",
    "hub_version_mismatch": "主机与当前 ADesk 协议版本不一致（主机：{host} · 本地：{local}）。请统一版本。",
    "hub_auth_failed": "邀请码不正确。",
    "hub_repo_mismatch": "与主机的仓库不同。请在相同仓库中加入，或克隆到新文件夹。",
    "hub_protocol_invalid": "共享房间收到无法处理的数据。",
    "hub_delete_forbidden": "仅可删除此电脑发送的消息。",
    "hub_code_in_use": "其他共享房间正在使用此邀请码。",
    "hub_already_connected": "已连接到共享房间。",
    "hub_message_truncated": "（以下省略：原文保存在发送方电脑）",
    "hub_branch_exists": "分支已存在。请输入其他名称，或切换到该分支后重试。",
    "hub_branch_invalid": "分支名称无效。",
    "hub_disconnect_before_delete": "请先关闭共享房间或断开连接。",
    "hub_worktree_dirty": "基准文件夹存在修改，未更新：{path}",
    "hub_worktree_missing": "基准文件夹不存在。请重新连接。",
    "hub_disconnected": "连接已断开 · 请重新连接。",
    "hub_reconnecting": "连接已断开 · 正在重新连接。",
    "hub_reconnect_failed": "无法连接到主机。请确认主机电脑已开机；若仍失败，请向主机索取新的邀请字符串。",
    "hub_join_mode_invalid": "请选择加入方式。",
    "hub_clone_folder_invalid": "请输入新文件夹名称。",
    "hub_role_required": "此共享房间不支持该操作。",
    "hub_worktree_kept": "基准文件夹存在修改，已保留：{path}",
    "hub_worktree_remove_failed": "无法清理基准文件夹：{path}",
    "hub_ai_running": "你的 AI 正在此房间运行。请结束后再断开连接。",
    "hub_clone_auth_failed": "请在终端或 IDE 中登录此仓库后重试。",
    "hub_clone_target_occupied": "克隆目标文件夹非空。请选择空文件夹。{path}",
    "hub_clone_failed": "无法克隆仓库。请检查远程地址和目标文件夹。{path}",
    "hub_worktree_path_occupied": "无法创建基准文件夹，位置已被占用。请检查文件夹。{path}",
    "hub_merge_room_required": "请先在此项目中打开或加入共享房间。",
    "hub_branch_unavailable": "尚未收到该参与者的分支状态。",
    "hub_merge_on_base": "无法在基础分支上执行合并。",
    "hub_merge_dirty": "存在未提交的修改。请提交后再合并。",
    "hub_merge_task_running": "请等待实现任务结束后再合并。",
    "hub_branch_unpushed": "该分支尚未推送到远程。",
}
