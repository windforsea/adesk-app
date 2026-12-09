# 제3자 고지

ADesk 자체는 MIT 라이선스를 따른다(`data/licenses/LICENSE.txt`). 배포판에는 다른 사람이 만든 소프트웨어도 들어 있다. 각 구성 요소는 자기 라이선스를 따른다. 아래 경로는 배포판 `adesk/` 폴더 기준이다.

## 구성 요소

| 구성 요소 | 버전 | 위치 | 라이선스 | 라이선스 원문 |
| --- | --- | --- | --- | --- |
| Python 임베디드 런타임 | 3.14 | `runtime/` | PSF-2.0 외 (안에 든 라이브러리별 조건 포함) | `runtime/LICENSE.txt` |
| pywebview | 6.2.1 | `runtime/Lib/site-packages/webview/` | BSD-3-Clause | `runtime/Lib/site-packages/pywebview-6.2.1.dist-info/licenses/LICENSE` |
| bottle | 0.13.4 | `runtime/Lib/site-packages/bottle.py` | MIT | `runtime/Lib/site-packages/bottle-0.13.4.dist-info/licenses/LICENSE` |
| psutil | 7.2.2 | `runtime/Lib/site-packages/psutil/` | BSD-3-Clause | `runtime/Lib/site-packages/psutil-7.2.2.dist-info/LICENSE` |
| pythonnet | 3.2.1 | `runtime/Lib/site-packages/pythonnet/` | MIT | `runtime/Lib/site-packages/pythonnet-3.2.1.dist-info/licenses/LICENSE` |
| clr_loader | 0.3.1 | `runtime/Lib/site-packages/clr_loader/` | MIT | `runtime/Lib/site-packages/clr_loader-0.3.1.dist-info/licenses/LICENSE` |
| cffi | 2.1.1 | `runtime/Lib/site-packages/cffi/` | MIT-0 | `runtime/Lib/site-packages/cffi-2.1.1.dist-info/licenses/LICENSE` |
| pycparser | 3.12 | `runtime/Lib/site-packages/pycparser/` | BSD-3-Clause | `runtime/Lib/site-packages/pycparser-3.12.dist-info/licenses/LICENSE` |
| proxy_tools | 0.1.0 | `runtime/Lib/site-packages/proxy_tools/` | MIT (Jonathan Tushman) | 패키지에 원문 파일이 없다. 패키지 메타데이터가 MIT로 표기한다. |
| typing_extensions | 4.16.0 | `runtime/Lib/site-packages/typing_extensions.py` | PSF-2.0 | `runtime/Lib/site-packages/typing_extensions-4.16.0.dist-info/licenses/LICENSE` |
| tzdata | 2026.6 | `runtime/Lib/site-packages/tzdata/` | Apache-2.0 | `runtime/Lib/site-packages/tzdata-2026.6.dist-info/licenses/` |
| Microsoft WebView2 SDK | 1.0.3856.49 | `runtime/Lib/site-packages/webview/lib/` 안의 `Microsoft.Web.WebView2.*.dll`, `WebView2Loader.dll` | BSD 형식 Microsoft 라이선스 | 이 문서의 「Microsoft WebView2 SDK」 절 |
| Lucide 아이콘 | - | `static/js/common/icons.js` | ISC, 일부 아이콘은 MIT(Feather) | 이 문서의 「Lucide 아이콘」 절 |
| Wanted Sans Variable | - | `static/fonts/WantedSansVariable.woff2` | SIL OFL 1.1 | `static/fonts/wanted-sans-OFL.txt` |
| JetBrains Mono | - | `static/fonts/JetBrainsMonoVariable.woff2` | SIL OFL 1.1 | `static/fonts/jetbrains-mono-OFL.txt` |

설치 파일 `ADesk-Setup.exe`에는 Microsoft Edge WebView2 Runtime 설치 도우미(Evergreen Bootstrapper)가 들어 있다. 이 도우미는 Microsoft 소프트웨어이며 Microsoft의 조건을 따른다. ADesk의 MIT 라이선스 대상이 아니다.

## 상표

OpenAI·Codex는 OpenAI의 상표이고, Claude는 Anthropic의 상표이며, Gemini·Antigravity는 Google의 상표다. 앱 안의 해당 로고(`static/js/common/model_catalog.js`)는 연결한 서비스를 구분하는 데만 쓴다. 이 로고와 이름은 ADesk의 MIT 라이선스 대상이 아니다. ADesk는 이 회사들과 제휴 관계가 없다.

## Microsoft WebView2 SDK

```text
Copyright (C) Microsoft Corporation. All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

   * Redistributions of source code must retain the above copyright notice,
     this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above copyright notice,
     this list of conditions and the following disclaimer in the documentation
     and/or other materials provided with the distribution.
   * The name of Microsoft Corporation, or the names of its contributors may
     not be used to endorse or promote products derived from this software
     without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
```

## Lucide 아이콘

`static/js/common/icons.js`의 아이콘 모양은 Lucide(https://lucide.dev)에서 가져왔다.

* MIT(Feather) 조건을 따르는 아이콘: `check`, `chevron-down`, `chevron-right`, `corner-down-left`, `trash-2`, `x`
* ISC 조건을 따르는 아이콘: `copy`, `file`, `folder`, `folder-open`, `folder-slash`(`folder` 변형), `git-branch`, `paperclip`, `send`, `settings`

```text
ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

```text
The MIT License (MIT) (for the icons listed above)

Copyright (c) 2013-present Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
