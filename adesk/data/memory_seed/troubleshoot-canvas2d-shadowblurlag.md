---
name: Troubleshoot:Canvas2D:ShadowBlurLag
kind: Troubleshoot
count: 1
updated: 2026-10-27
summary: 렌더링 루프에서 shadowBlur를 빼고 겹 스트로크나 미리 만든 방사형 그라디언트로 바꾼다.
---

- Canvas 2D 렌더링 루프에서 많은 객체에 shadowBlur·shadowColor를 쓰면 소프트웨어 블러 연산 때문에 객체가 늘수록 프레임이 크게 떨어진다.
- 해결: 루프에서 shadowBlur를 빼고 여러 겹 스트로크나 미리 그려 둔 방사형 그라디언트(createRadialGradient)로 바꾼다.
