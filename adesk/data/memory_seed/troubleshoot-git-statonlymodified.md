---
name: Troubleshoot:Git:StatOnlyModified
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: git status에만 M으로 보이고 git diff에는 없으면 색인의 파일 크기만 다른 것이다. hash-object와 rev-parse :<파일>이 같은 파일만 git add한다.
---

- 증상: `git status`가 파일 수십 개를 `M`으로 보이지만 `git diff --name-only`에는 나오지 않는다. `git update-index --refresh`는 `needs update`만 내고 고치지 못한다.
- 원인: 색인에 기록된 파일 크기가 CRLF 시절 크기다(`git ls-files --debug <파일>`의 size가 실제보다 줄 수만큼 크다). 그 뒤 어떤 도구가 같은 내용을 LF로 다시 써서 크기만 달라졌다. Git은 크기가 다르면 내용이 바뀌었다고 보고 새로 고침을 거부한다.
- 확인: 파일마다 `git hash-object <파일>`과 `git rev-parse :<파일>`이 같으면 실제 변경이 없다.
- 해결: 해시가 같은 파일만 골라 `git add -- <파일들>`을 실행한다. 스테이징되는 내용 차이는 없고 표시만 사라진다(`.gitattributes`의 `eol=lf`와 `core.autocrlf=true` 환경에서 확인).
