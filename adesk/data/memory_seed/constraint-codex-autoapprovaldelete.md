---
name: Constraint:Codex:AutoApprovalDelete
kind: Constraint
count: 1
updated: 2026-12-09
summary: Codex는 승인 요청 없는 실행에서 재귀 강제 삭제를 스스로 거부하고 단계를 실패로 끝낼 수 있다. 파일·폴더 삭제가 든 단계는 Codex에 맡기지 않고 다른 AI가 직접 지운다.
---

- 관찰: ADesk가 Codex를 실행 AI로 쓴 계획 단계에서 Codex 자동 승인 검토가 재귀 삭제 명령을 3번 모두 거부했다. 대상은 Git이 무시하는 `__pycache__`, `Remove-Item -LiteralPath <폴더> -Recurse -Force`(상대·절대 경로 모두), 추적되지 않는 큰 폴더였다. 같은 실행에서 파일 편집과 `git rm`·스테이징은 성공했다.
- 삭제가 막히면 Codex는 이어지는 편집도 하지 않고 실패로 보고했다. 같은 Codex로 재개해도 삭제는 풀리지 않았다.
- 원인: ADesk는 Codex를 승인 요청 없이(`approvalPolicy="never"`) 실행한다. 실행 기록에 승인 요청도, 삭제 명령의 실행 항목도 없었다. 사람에게 물을 수 없는 모드라 Codex가 재귀 강제 삭제를 위험 명령으로 보고 실행 전에 막는 것으로 본다 `[가설/임시]`.
- 대응: 로컬 파일·폴더 삭제가 든 단계는 Codex에 맡기지 않는다. 계획을 맡은 AI가 링크(정션) 여부와 대상 경로를 확인한 뒤 직접 지우고, 남은 편집만 실행 AI에게 재개시킨다.
