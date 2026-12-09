---
name: Troubleshoot:GitBash:TmpdirMissing
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: Git Bash의 mktemp -d가 실패하면 폴더 변수가 비고 뒤 명령이 현재 저장소에서 돈다. 임시 폴더는 mkdir -p로 직접 만들고 cd "$T" || exit로 막는다.
---

- 증상: Git Bash에서 `mktemp -d`가 "failed to create directory via template '…/tmp.XXXXXXXXXX'"로 실패한다. `TMPDIR`가 없는 폴더를 가리킬 때 생긴다. 다른 프로그램이 설치하며 `TMPDIR`를 바꿔 둔 경우가 있다. 이때도 `TMP`·`TEMP`는 정상일 수 있다.
- 위험: `T=$(mktemp -d); cd "$T"; …`처럼 쓰면 실패 때 `T`가 비고 `cd`만 실패해, 뒤 명령(`git init`, 파일 덮어쓰기, 정리용 `rm`)이 현재 폴더인 실제 저장소에서 돈다. Claude Code 셸 도구에서는 `set -e`도 이것을 막지 못한다.
- 해결: `mktemp -d -p "$TEMP"`를 쓰거나 `$LOCALAPPDATA/Temp/<이름>`을 `mkdir -p`로 직접 만든다. 그다음 `[ -n "$T" ] && cd "$T" || exit`로 막는다.
- 파일을 잠시 바꾸는 검사(백업 → 되돌리기 → 시험 → 복원)는 백업 성공을 확인한 뒤에만 되돌리기·복원을 실행한다. 격리 저장소 실험은 모든 Git 호출에 작업 폴더를 명시하고 `git rev-parse --show-toplevel`을 확인하는 스크립트 파일로 실행한다.
