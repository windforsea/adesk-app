# 제3자 고지

ADesk 자체는 MIT 라이선스를 따른다(`data/licenses/LICENSE.txt`). 배포판에는 다른 사람이 만든 소프트웨어도 들어 있다. 각 구성 요소는 자기 라이선스를 따른다. 아래 경로는 배포판 `adesk/` 폴더 기준이다.

## 구성 요소

| 구성 요소 | 버전 | 위치 | 라이선스 | 라이선스 원문 |
| --- | --- | --- | --- | --- |
| Python 임베디드 런타임 | 3.14 | `runtime/` | PSF-2.0 외 (안에 든 라이브러리별 조건 포함) | `runtime/LICENSE.txt` |
| pywebview | 6.2.1 | `runtime/Lib/site-packages/webview/` | BSD-3-Clause | `runtime/Lib/site-packages/pywebview-6.2.1.dist-info/licenses/LICENSE` |
| bottle | 0.13.5 | `runtime/Lib/site-packages/bottle.py` | MIT | `runtime/Lib/site-packages/bottle-0.13.5.dist-info/licenses/LICENSE` |
| psutil | 7.2.2 | `runtime/Lib/site-packages/psutil/` | BSD-3-Clause | `runtime/Lib/site-packages/psutil-7.2.2.dist-info/LICENSE` |
| pythonnet | 3.2.1 | `runtime/Lib/site-packages/pythonnet/` | MIT | `runtime/Lib/site-packages/pythonnet-3.2.1.dist-info/licenses/LICENSE` |
| clr_loader | 0.3.1 | `runtime/Lib/site-packages/clr_loader/` | MIT | `runtime/Lib/site-packages/clr_loader-0.3.1.dist-info/licenses/LICENSE` |
| cffi | 2.1.1 | `runtime/Lib/site-packages/cffi/` | MIT-0 | `runtime/Lib/site-packages/cffi-2.1.1.dist-info/licenses/LICENSE` |
| pycparser | 3.12 | `runtime/Lib/site-packages/pycparser/` | BSD-3-Clause | `runtime/Lib/site-packages/pycparser-3.12.dist-info/licenses/LICENSE` |
| segno | 1.6.6 | `runtime/Lib/site-packages/segno/` | BSD-3-Clause | `runtime/Lib/site-packages/segno-1.6.6.dist-info/licenses/LICENSE` |
| proxy_tools | 0.1.0 | `runtime/Lib/site-packages/proxy_tools/` | BSD-2-Clause | 이 문서의 「proxy_tools」 절 |
| typing_extensions | 4.16.0 | `runtime/Lib/site-packages/typing_extensions.py` | PSF-2.0 | `runtime/Lib/site-packages/typing_extensions-4.16.0.dist-info/licenses/LICENSE` |
| tzdata | 2026.6 | `runtime/Lib/site-packages/tzdata/` | Apache-2.0 | `runtime/Lib/site-packages/tzdata-2026.6.dist-info/licenses/` |
| Microsoft WebView2 SDK | 1.0.3856.49 | `runtime/Lib/site-packages/webview/lib/` 안의 `Microsoft.Web.WebView2.*.dll`, `WebView2Loader.dll` | BSD 형식 Microsoft 라이선스 | 이 문서의 「Microsoft WebView2 SDK」 절 |
| Lucide 아이콘 | - | `static/js/common/icons.js` | ISC, 일부 아이콘은 MIT(Feather) | 이 문서의 「Lucide 아이콘」 절 |
| Wanted Sans Variable | - | `static/fonts/WantedSansVariable.woff2` | SIL OFL 1.1 | `static/fonts/wanted-sans-OFL.txt` |
| JetBrains Mono | - | `static/fonts/JetBrainsMonoVariable.woff2` | SIL OFL 1.1 | `static/fonts/jetbrains-mono-OFL.txt` |
| Pretendard JP Variable | 1.3.9 | `static/fonts/PretendardJPVariable.woff2` | SIL OFL 1.1 | `static/fonts/pretendard-jp-OFL.txt` |
| PDF.js (pdfjs-dist, legacy 배포본) | 6.5.438 | `static/vendor/pdfjs/pdf.min.mjs`, `pdf.worker.min.mjs` | Apache-2.0 | `static/vendor/pdfjs/LICENSE` |
| Adobe CMap 글자표 | PDF.js 6.5.438 동봉본 | `static/vendor/pdfjs/cmaps/` | BSD-3-Clause | `static/vendor/pdfjs/cmaps/LICENSE` |
| Foxit 기본 글꼴 | PDF.js 6.5.438 동봉본 | `static/vendor/pdfjs/standard_fonts/Foxit*.pfb` | BSD-3-Clause | `static/vendor/pdfjs/standard_fonts/LICENSE_FOXIT` |

동봉 Python은 python.org의 Windows 임베디드 배포본이다. ADesk는 여기에서 경로 설정 파일 `python314._pth`와 쓰지 않는 `libtommath.dll`을 빼고 위 패키지를 더했다. Python 소스와 나머지 실행 파일은 바꾸지 않았다.

설치 파일 `ADesk-Setup.exe`에는 Microsoft Edge WebView2 Runtime 설치 도우미(Evergreen Bootstrapper)가 들어 있다. 이 도우미는 Microsoft 소프트웨어이며 Microsoft의 조건을 따른다. ADesk의 MIT 라이선스 대상이 아니다.

## 맥·리눅스판

맥·리눅스 묶음은 위 표의 동봉 Python, pythonnet, clr_loader, cffi, pycparser, Microsoft WebView2 SDK, 설치 도우미를 쓰지 않는다. 나머지 구성 요소는 같고 패키지 위치가 `runtime/lib/python3.14/site-packages/`로 바뀐다. 아래 구성 요소를 더 쓴다.

| 구성 요소 | 버전 | 위치 | 라이선스 | 라이선스 원문 |
| --- | --- | --- | --- | --- |
| Python ([python-build-standalone](https://github.com/astral-sh/python-build-standalone) 빌드) | 3.14.11 | `runtime/` | PSF-2.0 | `runtime/lib/python3.14/LICENSE.txt` |
| Python에 든 라이브러리(OpenSSL, SQLite, bzip2, expat, libedit, libffi, liblzma, libuuid, mpdecimal, ncurses, zlib, zlib-ng, zstd) | 위 빌드 동봉본 | `runtime/` | 라이브러리별 조건 | `runtime/LICENSES.txt` |
| PyGObject (리눅스) | 3.50.2 | `gi/`, `pygtkcompat/` | LGPL-2.1 | `pygobject-3.50.2.dist-info/licenses/COPYING` |
| pycairo (리눅스) | 1.29.2 | `cairo/` | LGPL-2.1-only 또는 MPL-1.1 | `pycairo-1.29.2.dist-info/licenses/` |
| PyObjC (맥: core, Cocoa, Quartz, Security, UniformTypeIdentifiers, WebKit) | 13.1 | `objc/`, `AppKit/`, `Cocoa/`, `CoreFoundation/`, `Foundation/`, `JavaScriptCore/`, `PyObjCTools/`, `Quartz/`, `Security/`, `UniformTypeIdentifiers/`, `WebKit/` | MIT | 이 문서의 「PyObjC」 절 |

ADesk는 이 Python에서 쓰지 않는 파일(Tcl/Tk, IDLE, pip, 헤더, `_dbm` 모듈)을 뺐다. PyGObject와 pycairo는 PyPI의 원본 소스를 고치지 않고 빌드했으며, 별도 폴더의 파일이라 사용자가 다른 버전으로 바꿀 수 있다. GTK, WebKitGTK, GStreamer는 묶음에 없고 사용자 OS의 것을 쓴다.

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

## proxy_tools

패키지 메타데이터는 MIT로 표기하지만 원본 저장소(https://github.com/jtushman/proxy_tools)의 `LICENSE.txt`는 아래 BSD 라이선스다. 원본 저장소의 원문을 따른다.

```text
The BSD License (BSD)

Copyright (c) 2013 Armin Ronacher
Copyright (c) 2014 Jonathan Tushman

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

  * Redistributions of source code must retain the above copyright
    notice, this list of conditions and the following disclaimer.
  * Redistributions in binary form must reproduce the above copyright
    notice, this list of conditions and the following disclaimer in the
    documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL <COPYRIGHT HOLDER> BE LIABLE FOR ANY
DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF
THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Lucide 아이콘

`static/js/common/icons.js`의 아이콘 모양은 Lucide(https://lucide.dev)에서 가져왔다.

* MIT(Feather) 조건을 따르는 아이콘: `check`, `chevron-down`, `chevron-right`, `corner-down-left`, `monitor`, `trash-2`, `x`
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

## PyObjC

```text
(This is the MIT license, note that libffi-src is a separate product with its own license)

Copyright 2002, 2003 - Bill Bumgarner, Ronald Oussoren, Steve Majewski, Lele Gaifax, et.al.
Copyright 2003-2025 - Ronald Oussoren

 Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

 The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```
