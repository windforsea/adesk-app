---
name: Constraint:Browser:HeadlessScreenshotBottomCut
kind: Constraint
count: 1
updated: 2026-12-09
summary: msedge --headless=new는 보이는 영역이 --window-size 높이보다 약 93px 작고, --screenshot PNG에서 그 아래의 SVG 도형이 빠질 수 있다. 창 높이를 내용보다 100px 넘게 크게 잡고, --screenshot에는 절대 경로를 준다.
---

- Windows `msedge --headless=new --window-size=W,H`에서 보이는 영역(`innerHeight`)은 창 높이보다 약 93px 작다(2248×684에서 591, 400×600에서 507).
- `--screenshot` PNG에서 보이는 영역 아래에 걸친 SVG 도형 일부가 오류·경고 없이 빠진다. 같은 SVG의 다른 도형은 보여서 그림 오류처럼 읽힌다.
- 창 높이를 내용 바닥보다 100px 넘게 크게 잡으면 모두 찍힌다. 두 그림을 픽셀 비교할 때도 창 높이를 넉넉히 준다.
- `--screenshot`에 상대 경로를 주면 PNG가 생기지 않았다. 절대 경로를 준다.
