---
name: Troubleshoot:ClaudeCode:BashSetE
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: Claude Code 셸 도구에서는 set -e가 실패 뒤에도 멈추지 않는다. 실패하면 멈춰야 하는 단계는 cmd1 && cmd2로 잇는다.
---

- Claude Code 셸 도구(Windows Git Bash에서 확인)는 명령을 `{ eval '…'; } && { … }` 목록 안에서 실행한다. bash는 `&&` 목록 안에서 `set -e`를 무시하므로, 첫머리에 `set -e;`를 써도 중간 명령이 실패한 뒤 다음 명령이 계속 실행된다.
- 실패하면 멈춰야 하는 여러 단계(임시 폴더 만들기 → 이동 → 파일 변경, 커밋 → 인덱스 갱신 등)는 `cmd1 && cmd2 && …`로 잇거나 `cd "$T" || exit`처럼 단계마다 막는다.
- 사례: `set -e; T=$(mktemp -d); cd "$T"; git init proj`에서 `mktemp`가 실패했는데도 멈추지 않아 실제 저장소 안에 시험 저장소가 생겼다.
- 작업 트리와 스테이징본을 바이트로 비교할 때 `core.autocrlf=true`면 줄 끝이 다를 수 있다. `\r\n`을 `\n`으로 바꾼 뒤 비교한다.
