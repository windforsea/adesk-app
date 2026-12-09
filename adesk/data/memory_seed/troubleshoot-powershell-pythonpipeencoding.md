---
name: Troubleshoot:PowerShell:PythonPipeEncoding
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: PowerShell 파이프로 Python·Node에 넘긴 한글이 ?로 바뀐다. $OutputEncoding을 UTF-8로 지정하거나 UTF-8 파일로 실행하고, 치환 뒤 파일을 다시 읽어 확인한다.
---

- Windows PowerShell의 here-string을 Python 표준 입력으로 넘길 때 `$OutputEncoding`이 UTF-8이 아니면 한글 등 ASCII 밖 문자가 `?`로 바뀐다. 파일 입출력의 `encoding="utf-8"`만으로는 파이프 입력 변환을 막지 못한다. Node.js 표준 입력도 같다.
- 파이프로 넘기기 전에 같은 PowerShell 프로세스에서 `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`를 지정한다. 또는 코드를 UTF-8 파일로 저장해 실행하거나, 문자열을 `\uXXXX` 이스케이프로 넣는다.
- 바뀐 문자는 구문 검사를 통과하므로 놓치기 쉽다. `??` 두 글자로 바뀐 비교 키는 동작 테스트에서야 드러났다. 치환 뒤에는 파일을 UTF-8로 다시 읽어 적용 여부와 글자를 확인한다.
