---
name: Constraint:Windows:CommandLineLength
kind: Constraint
count: 1
updated: 2026-10-27
summary: 긴 프롬프트·지시문은 명령줄 인자 대신 파일이나 stdin으로 넘긴다(한도 32,767자, cmd.exe 8,191자).
---

- Windows CreateProcess 명령줄 한도는 인용·이스케이프·끝 NUL을 포함해 32,767 UTF-16 단위이고, cmd.exe를 거치면 8,191자다. 긴 프롬프트·지시문은 명령줄 인자로 넘기지 말고 파일이나 stdin으로 넘긴다.
