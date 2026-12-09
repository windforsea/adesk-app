---
name: Troubleshoot:Python:AsyncioWaitForQueueLoss
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: asyncio.wait_for로 queue.get을 감싸면 시간 제한 순간에 꺼낸 항목이 버려진다. asyncio.wait(timeout=…)로 기다리고 끝난 get 결과를 먼저 돌려준다.
---

- `asyncio.wait_for(receive(), timeout)`로 감싼 안쪽 함수가 `queue.get()`을 기다리면, 안쪽 작업이 큐에서 항목을 막 꺼낸 순간 시간 제한이 끝날 때 그 항목이 버려진다. 짧은 제한(20밀리초)으로 반복 호출하는 수신 루프에서 드물게 생긴다(단독 60건 중 1건, 병렬 부하 20건 중 1건). 증상은 「마지막 알림·응답이 가끔 사라짐」이다.
- 해결: 바깥 `wait_for`를 없애고 `asyncio.wait((get_task, ...), timeout=timeout, return_when=FIRST_COMPLETED)`로 대기 자체에 제한을 준다. 그 뒤 작업을 취소·회수하고, `get_task.done() and not get_task.cancelled()`이면 결과를 먼저 돌려준다. 제한에 걸렸으면 `asyncio.TimeoutError`를 직접 낸다. 대기 중인 `Queue.get()`은 취소되면 항목을 꺼내지 않으므로 유실이 없다.
- 확인 방법: 대상 테스트 단독 30회와 파일 전체 병렬 10회를 반복해 실패 0회를 본다. 한두 번 통과만으로 고쳤다고 보지 않는다.
