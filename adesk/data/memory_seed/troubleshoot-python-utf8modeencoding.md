---
name: Troubleshoot:Python:Utf8ModeEncoding
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: PYTHONUTF8=1이면 locale.getpreferredencoding이 utf-8을 돌려준다. 시스템 코드 페이지는 locale.getencoding()으로 얻고, 실행 중 로그는 read1과 flush로 바로 쓴다.
---

- Windows에서 `PYTHONUTF8=1`이 켜지면 `locale.getpreferredencoding(False)`가 `'utf-8'`을 돌려줘 시스템 ANSI 코드 페이지(예: `cp949`)와 달라진다. UTF-8 디코딩 실패 뒤 시스템 코드 페이지로 다시 읽을 때는, 이 값이 UTF-8이면 `locale.getencoding()`을 보조 인코딩으로 쓴다.
- `subprocess.Popen(..., stdout=subprocess.PIPE)`의 `BufferedReader.read(16384)`는 버퍼가 차거나 EOF가 될 때까지 돌아오지 않아, 실행 중 로그 파일이 0바이트로 머물 수 있다. `getattr(stream, "read1", stream.read)`와 쓰기마다 `flush()`를 쓰면 실행 중에도 출력이 바로 파일에 남는다.
