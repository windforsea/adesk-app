---
name: Constraint:Windows:CommandLineLength
kind: Constraint
updated: 2026-10-27
---

- Windows CreateProcess 명령줄 한도는 인용·이스케이프·끝 NUL을 포함해 32,767 UTF-16 단위이고, cmd.exe를 거치면 8,191자다. 긴 프롬프트·지시문은 명령줄 인자로 넘기지 말고 파일이나 stdin으로 넘긴다.
