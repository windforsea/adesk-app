---
name: Troubleshoot:Canvas2D:ObjectLimitLOD
kind: Troubleshoot
count: 1
updated: 2026-10-27
summary: 피해 숫자·파티클 배열에 상한을 두고 넘으면 오래된 것부터 지운다.
---

- 피해 숫자·파티클 객체를 상한 없이 배열에 쌓으면 가비지 컬렉션 지연과 프레임 저하가 생긴다.
- 해결: 배열에 상한을 두고 넘으면 오래된 것부터 지운다. 파티클은 최대 개수와, 일정 수를 넘으면 새로 만드는 수를 줄이는 규칙을 둔다.
