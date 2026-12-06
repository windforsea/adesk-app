---
name: Troubleshoot:Canvas2D:ViewportCulling
kind: Troubleshoot
count: 1
updated: 2026-10-27
summary: 카메라 화면 경계 상자(여유 포함) 안의 객체만 그린다.
---

- 객체가 수백 개 쌓일 때 화면 밖 객체까지 매 프레임 그리면 그리기 호출 부담이 커진다.
- 해결: 카메라 기준 화면 경계 상자(가장자리 여유 포함)를 계산해 그 안의 객체만 그린다.
