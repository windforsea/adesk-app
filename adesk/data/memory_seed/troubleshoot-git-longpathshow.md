---
name: Troubleshoot:Git:LongPathShow
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: Windows의 깊은 임시 폴더 아래에서 Git 명령이 Filename too long으로 실패하면 소스 회귀로 단정하지 말고 짧은 경로에서 다시 확인한다.
---

- Windows에서 pytest-xdist 작업 폴더(`popen-gw*`)와 긴 테스트 이름이 깊은 임시 폴더 아래에 겹치면, 커밋에 파일이 있어도 `git show <commit>:<path>`가 `Filename too long`으로 실패할 수 있다. `git show --stat`에는 그 파일이 보인다.
- 같은 테스트를 짧은 `--basetemp` 폴더에서 순차 실행하면 통과했다.
- 이 오류가 나면 Git stderr와 커밋 파일 목록을 먼저 확인하고, `--basetemp` 경로를 줄여 실패한 테스트만 다시 돌린다. 소스 회귀나 커밋 누락으로 단정하지 않는다. 자주 생기면 `git config core.longpaths true`를 검토한다.
