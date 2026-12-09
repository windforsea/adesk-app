---
name: Constraint:Browser:HeadlessWebAnimations
kind: Constraint
count: 1
updated: 2026-12-09
summary: 헤드리스 Edge의 --virtual-time-budget에서는 Web Animations 시간이 흐르지 않고, 실제 시간 헤드리스도 visibilityState가 hidden이라 animation.finished가 늦게 풀린다. 재생 확인은 CDP로 Page.bringToFront·Emulation.setFocusEmulationEnabled를 건 뒤 실제 시간으로 보거나, 애니메이션을 pause·currentTime으로 멈춰 시점별로 잰다.
---

- Windows Edge `--headless=new --virtual-time-budget=N --dump-dom`에서 `el.animate()`로 만든 애니메이션은 playState가 running이어도 currentTime이 0에 머문다. 화면 프레임이 돌지 않아 대기 중(pending) 시작이 확정되지 않는다. CSS 애니메이션을 pause한 뒤 currentTime으로 맞춰 재는 방식은 영향을 받지 않는다.
- 가상 시간 없이 `--remote-debugging-port`로 띄운 실제 시간 헤드리스에서도 `document.visibilityState`가 `hidden`이다. 문서 시계와 playState는 흐르지만 `animation.finished` Promise가 수 초~수십 초 늦게 풀려, 그 Promise를 기다리는 장면 재생이 멈춘 것처럼 보인다.
- CDP `Page.bringToFront`와 `Emulation.setFocusEmulationEnabled {enabled:true}`를 보내면 visibilityState가 visible이 되어 제때 풀린다. 그래도 단계가 0.5~3초 늦는 실행이 가끔 있다. Edge 실행 인자에 `--disable-renderer-backgrounding --disable-background-timer-throttling --disable-backgrounding-occluded-windows`도 함께 준다.
- Node 24의 내장 `WebSocket`·`fetch`로 패키지 설치 없이 CDP를 쓸 수 있다(`/json/list`에서 page 대상의 webSocketDebuggerUrl).
