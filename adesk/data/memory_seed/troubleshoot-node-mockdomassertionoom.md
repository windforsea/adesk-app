---
name: Troubleshoot:Node:MockDomAssertionOom
kind: Troubleshoot
count: 1
updated: 2026-10-27
summary: 모의 DOM 요소는 현재 목록 컨테이너 안에서 찾고 assert.ok(a === b)처럼 불리언으로 비교한다.
---

- Node 테스트의 모의 DOM에서 순환 참조가 있는 DOM 객체를 assert.strictEqual로 비교하다 실패하면, 실패 메시지 직렬화가 Array buffer allocation failed로 끝날 수 있다. 다시 그린 뒤 document 전체에서 찾으면 제거된 이전 요소가 나올 수도 있다.
- 해결: 현재 목록 컨테이너 안에서 찾고, 요소 비교는 assert.ok(actual === expected)처럼 불리언으로 검사한다.
