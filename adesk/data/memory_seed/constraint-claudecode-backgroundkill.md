---
name: Constraint:ClaudeCode:BackgroundKill
kind: Constraint
count: 1
updated: 2026-12-09
summary: 셸 명령이 도구 제한을 넘겨 백그라운드로 가면 TaskStop 뒤에도 자식 프로세스(grep·head·find·tail)가 남는다. 긴 검색은 범위를 좁히고, 멈춘 뒤 남은 자식을 찾아 끈다.
---

- Claude Code(Windows Git Bash)에서 셸 명령이 도구 제한(기본 120초)을 넘기면 자동으로 백그라운드로 넘어간다. TaskStop은 「Successfully stopped」를 돌려주지만 bash만 끝나고 파이프의 자식(`grep.exe`·`head.exe`·`find.exe`·`sleep.exe`)은 남는다. Git Bash가 파이프 명령을 중간 프로세스로 띄워, 자식의 Windows 부모가 먼저 없어지기 때문이다.
- 재현: `(sleep 40; echo x) | grep x | head`를 백그라운드로 띄워 멈추면 40초가 끝날 때까지 `sleep.exe`·`grep.exe`·`head.exe`가 남는다.
- 남은 자식은 끝난 뒤 결과를 출력 파일에 덮어쓸 수 있다. 멈춘 작업의 출력 파일에 결과가 있으면 수정 시각으로 멈추기 전 결과인지 판단한다.
- Monitor(`tail -f … | grep --line-buffered`)로 로그를 감시하다 멈춰도 `tail.exe`·`grep.exe`가 남는다. 한 번만 알림이 필요하면 `until grep -q 패턴 파일; do sleep 5; done`을 백그라운드 명령으로 쓴다.
- ADesk는 남은 프로세스가 끝날 때까지 그 호출을 「백그라운드 대기」로 둔다. TaskStop 뒤에는 PowerShell `Get-CimInstance Win32_Process`에서 명령줄로 남은 자식을 찾아 `Stop-Process`로 끈다.
- 디스크 전체 `find /`나 큰 폴더의 재귀 `grep -r`는 쓰지 않는다. 검색 범위를 파일 하나나 좁은 폴더로 줄인다. 오래 걸리는 검증은 처음부터 백그라운드로 띄우고 출력을 파일로 남긴다.
