---
name: Troubleshoot:Browser:HeadlessScreenshot
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: msedge --headless --screenshot이 파일을 만들지 않으면 절대 경로를 준다. 지연 로딩 이미지는 끝까지 스크롤해 받은 뒤 전체 캡처한다.
---

- 증상: Windows에서 `msedge --headless=new --screenshot=<경로>`가 종료 코드 0이나 2로 끝났지만 파일을 만들지 않았다. 원인은 확인하지 못했다. 같은 증상에서 상대 경로 대신 절대 경로를 주자 파일이 생긴 사례가 있다.
- `loading="lazy"` 이미지는 전체 페이지 캡처에서 빈 틀로 찍힌다. 먼저 `window.scrollTo`로 끝까지 내려 이미지를 받은 뒤 찍는다. 다시 읽어도 스크롤 위치가 남으므로 첫 화면을 찍기 전에 `scrollTo(0,0)`을 한다.
- 폭·테마·가로 넘침을 여러 번 확인할 때는 CDP(`--remote-debugging-port`)나 브라우저 자동화 도구로 페이지를 열어 둔 채 창 크기와 `prefers-color-scheme`를 바꿔 가며 찍는다.
- 스크립트를 끈 표시를 확인할 때는 `<script>` 블록을 지운 사본을 연다.
