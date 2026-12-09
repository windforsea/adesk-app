---
name: Troubleshoot:PowerShell:GhJqQuoting
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: PowerShell 5.1에서 gh --jq 식에 공백·큰따옴표가 있으면 인자가 둘로 갈라진다. 공백 없는 jq 식을 쓰거나 그 명령은 Bash에서 실행한다.
---

- Windows PowerShell 5.1에서 `gh api ... --jq '.a + " " + .b'`처럼 jq 식 안에 큰따옴표와 공백이 있으면, 인자가 둘로 갈라져 `accepts 1 arg(s), received 2` 오류가 난다. 같은 명령은 Git Bash에서 정상 동작한다.
- 해결: jq 식은 `--jq .status`처럼 공백·큰따옴표 없이 쓰고 값을 따로 조회하거나, 그 명령은 Bash로 실행한다.
- `gh api -X PUT ... -f "source[branch]=gh-pages"`처럼 `-f` 값은 PowerShell 5.1에서도 정상 전달된다.
