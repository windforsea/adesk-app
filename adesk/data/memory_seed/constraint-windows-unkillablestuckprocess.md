---
name: Constraint:Windows:UnkillableStuckProcess
kind: Constraint
count: 1
updated: 2026-12-09
summary: Win32_Process에는 보이는데 Get-Process·taskkill이 "no running instance"로 못 찾는 프로세스는 커널 대기에 걸린 것이라 강제 종료가 안 된다. 재부팅하거나 관련 드라이버 프로그램을 다시 시작해 정리하고, 종료 명령을 반복하지 않는다.
---

- 증상: CPU 과부하 중에 띄운 CLI 프로세스가 끝나지 않고 수십 분 남는다. `Get-CimInstance Win32_Process`에는 PID가 보이지만 `Get-Process -Id`는 찾지 못하고, `taskkill /PID <id> /T /F`는 "There is no running instance of the task"로 실패한다.
- 원인: 프로세스가 커널 대기에 걸려 종료를 끝내지 못한 상태다. 어떤 드라이버가 붙잡았는지는 확인하지 못했다(클라우드 드라이브·네트워크 드라이버 후보) `[가설/임시]`.
- 대응: 종료 명령을 반복하지 않는다. 재부팅하거나 관련 드라이버 프로그램을 다시 시작해 정리한다. ADesk가 「CLI가 종료를 끝내지 못했습니다」라고 안내하면 이 상태다.
