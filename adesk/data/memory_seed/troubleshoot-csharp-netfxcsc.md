---
name: Troubleshoot:CSharp:NetFxCsc
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: Windows 기본 .NET Framework csc.exe는 C# 5까지만 받고 TLS 1.2를 기본으로 쓰지 않는다. 최신 문법을 피하고 SecurityProtocol을 3072로 지정하며, 한글 소스는 /codepage:65001로 컴파일한다.
---

- Windows 기본 `%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`는 C# 5까지만 받는다(`$"..."`, `?.`, `nameof`, 식 본문 멤버, `out var` 불가).
- 대상 프레임워크 특성 없이 이 csc로 만든 실행 파일은 `ServicePointManager.SecurityProtocol` 기본값이 `Ssl3, Tls`라서 TLS 1.2 이상만 받는 사이트 접속이 `WebException`으로 실패한다. 요청 전에 `ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;`를 넣는다.
- 한글 문자열이 든 소스는 UTF-8로 저장하고 `/codepage:65001`로 컴파일해야 깨지지 않는다.
- `ZipFile`은 `/r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll`로 쓰며, 한글 폴더 이름이 든 ZIP도 그대로 푼다.
