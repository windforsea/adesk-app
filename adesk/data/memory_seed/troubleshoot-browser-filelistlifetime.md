---
name: Troubleshoot:Browser:FileListLifetime
kind: Troubleshoot
count: 1
updated: 2026-10-27
summary: 파일 선택 처리는 첫 await 전에 Array.from(input.files)로 배열을 만들어 쓴다.
---

- 파일 선택 처리에서 첫 await 뒤에 input.files(FileList)를 읽으면, 그 사이 input.value 초기화로 목록이 비어 있을 수 있다.
- 해결: await 전에 Array.from(input.files)로 File 배열을 만들고 그 배열을 쓴다.
