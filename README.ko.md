# ADesk

[English](README.md) | 한국어

**앱 지원 언어** · 한국어 · English · 日本語 · 简体中文 · Español

**AI를 바꿔도, 하던 일은 이어집니다**

ADesk는 구독 한도를 아껴 쓰는 Windows용 AI 코딩 앱입니다. AI가 다른 AI를 기다리느라 한도를 쓰지 않습니다. 기다리는 일은 앱이 하고, 계획이 끝나면 긴 대화 대신 계획서를 넘깁니다. Claude와 세운 계획을 Codex에 맡겨도 다시 설명할 필요가 없습니다.

구독 하나로도 시작할 수 있습니다. 구독을 더하면 맡길 AI 후보가 늘어납니다. Python을 포함해도 앱 용량이 작습니다.

https://github.com/user-attachments/assets/918a4258-9eb0-4321-854f-9ef9ebe8fa92

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://windforsea.github.io/adesk-app/assets/chat-main-dark.webp">
  <img src="https://windforsea.github.io/adesk-app/assets/chat-main-light.webp" alt="구현 진행 중인 ADesk 화면" width="800">
</picture>

## 요점

| 요점 | 설명 |
| --- | --- |
| 다시 설명하지 않습니다 | 대화 기록·프로젝트 맵·공유 메모리에서 필요한 부분을 찾습니다. |
| 한도를 나눠 씁니다 | 난이도·벤치 점수·남은 한도로 맡길 AI를 추천합니다. |
| 결정은 사람이 합니다 | 고칠 범위를 승인하고 단계마다 결과를 확인합니다. |

## 덜 고치고, 고칠 때도 적게 씁니다

계획 단계의 **90%**가 한 번에 끝났고, 중계 AI의 판정과 재수정을 거쳐 **98%**를 최종 수락했습니다. 앱 밖에서는 고칠 일이 생길 때마다 비싼 상위 AI가 쌓인 대화를 다시 읽고 지시합니다. ADesk에서는 앱이 계획서와 보고를 전달하고 중계 AI가 결과만 판정합니다.

| 항목 | 일반 방식 | ADesk | 차이 |
| --- | --- | --- | --- |
| 지시·보고 토큰(작업당) | AI가 직접 중개 11.45M | 0.25M | **1/45** |
| 추정 비용(작업당) | AI가 직접 중개 US$8.71 | US$1.55 | **1/5.6** |
| 추정 비용(작업당) | AI가 직접 감독 US$4.40 | US$1.55 | **1/2.8** |
| 재작업이 있던 작업의 상위 AI 비용 | AI가 직접 감독 US$6.16 | US$0.46 | **1/13** |
| 한 번에 완료 | AI가 직접 지시 81% | 계획 단계 90% | **9%포인트 높음** |
| 프로젝트 맵 | AI가 맵을 검색 2.42M 토큰 | 필요한 줄만 전달 1.40M 토큰 | **42% 적음** |
| 지난 대화에서 찾은 정답 | 낱말 수로 검색 45.5% | 69.2% | **1.5배** |
| 대화 찾기 입력(정답 1건당) | grep으로 검색 약 18K 토큰 | 약 7K 토큰 | **1/2.5** |
| 중지 뒤 남는 프로세스(중간 프로그램이 먼저 끝난 경우) | Claude CLI에서 중지, 8번 모두 남음 | 8번 모두 종료 | **남지 않음** |

- 개발자 한 명의 기록과 시험입니다. 토큰·비용·완료 비율은 같은 과제를 비교한 값이 아니므로, 차이 전부가 ADesk의 효과는 아닙니다.
- 비용은 2026년 11월 10일 제품 단가표로 환산한 추정값입니다. 실제 구독 청구액이 아닙니다.
- AI가 직접 중개할 때의 지시·보고 토큰에는 계획 대화가 들어 있습니다. 맵은 조건마다 한 번 쟀습니다.

표본 수와 계산 방법은 [운영 기록](https://windforsea.github.io/adesk-app/#evidence)에 있습니다.

## 주요 기능

- 한 대화에서 `@코덱스`·`@클로드`·`@안티`·`@그록`으로 AI를 부릅니다. 여러 AI를 함께 부르면 AI마다 따로 답합니다.
- 안드로이드 휴대폰 앱(1.0.6)과 다른 PC의 ADesk에서 내 PC에 원격 접속합니다. 자리를 비워도 승인·질문·실패·완료 알림을 휴대폰으로 받고 바로 답합니다.
- 대화 위 할 일 칸에서 고칠 파일과 단계를 승인합니다. 프로젝트 맵은 파일별 역할을 전달합니다.
- 같은 폴더에서 선행 조건을 충족하고 수정 경로가 겹치지 않는 독립 단계를 신청 카드에서 함께 선택합니다. 논리 충돌은 따로 확인하세요.
- 워크트리 전용 방에서 별도 작업이나 GitHub PR을 검토합니다. 필요하면 로컬로 병합하며 자동으로 푸시하지 않습니다.
- AI별 대화 맥락을 확인하고 실행 중에 지시를 더하거나 멈춥니다.
- 보고 카드에서 검증 결과와 사용자 확인 항목을 읽습니다. View에서 결과를 열고 비교합니다. 수락한 단계는 Git에 남깁니다.
- 설정에서 앱 화면 언어를 바꿀 수 있습니다.

## 잘 맞는 경우

- 여러 AI 구독의 한도를 나눠 쓰려는 사람
- 긴 작업을 여러 날, 여러 AI로 이어 가는 사람
- 고칠 범위를 먼저 보고 승인하려는 사람
- 코드를 잘 몰라도 결과 화면으로 확인하려는 사람

## 다른 도구가 맞는 경우

- macOS·Linux에서 실제 PC 확인을 마친 정식판이 필요한 사람
- 코드 편집기 안에서 직접 고치며 작업하는 사람
- 터미널만으로 작업하려는 사람
- 계획 승인 없이 끝까지 자동으로 돌리려는 사람

## 기록과 개인정보

ADesk 개발자는 사용자 정보를 수집하지 않으며, 대화·코드·작업 기록을 받는 중앙 서버나 중계 서버를 운영하지 않습니다. 개인 방의 기록은 사용자의 프로젝트 폴더에만 저장합니다. 공용 방은 참여자끼리 기록을 공유합니다. AI 요청은 사용자가 고른 CLI가 각 AI 제공사로 직접 보냅니다. AI 제공사는 요청과 첨부 자료를 받습니다. 원격 접속은 등록한 기기만 내 PC에 연결하며, 직결이 어려울 때만 Tailscale 중계 서버를 암호화 통과합니다.

단계마다 다른 제공사의 AI를 고르면 한 제공사에 전달되는 작업 맥락을 나눌 수 있습니다.

[기능과 시연 보기](https://windforsea.github.io/adesk-app/#features)

## 설치

앱 본체 크기는 Python을 포함한 파일의 압축 전 합계입니다. 별도 CLI, WebView2와 사용자 데이터는 제외합니다.

- Windows 10·11 64비트에서 동작합니다. Python은 앱에 들어 있습니다.
- macOS(Apple 칩)와 Linux(x86_64)는 Beta로 제공합니다. 개발자에게 맥과 리눅스 PC가 없어 자동 시험만 했습니다(macOS 15, Ubuntu 22.04·24.04·26.04). 실제 PC에서는 아직 써 보지 못했습니다. 써 보고 결과를 [GitHub Issues](https://github.com/windforsea/adesk-app/issues)로 알려 주시면 큰 도움이 됩니다. 설치 명령은 `curl -fsSL https://github.com/windforsea/adesk-app/releases/download/v0.16.1/install.sh | sh`입니다([macOS·Linux 설치 안내](https://windforsea.github.io/adesk-app/#install-unix)). 맥·리눅스판은 같은 번호라도 뒤에 고친 내용이 더 들어갈 수 있으며, 그 소스는 설치 묶음 안에 있습니다.
- Codex·Claude·Antigravity·Grok 가운데 하나만 구독해도 됩니다.
- [배포 사이트](https://windforsea.github.io/adesk-app/)에서 `ADesk-Setup.exe`를 내려받아 실행합니다. [설치 방법](https://windforsea.github.io/adesk-app/#install)과 [문제 해결](https://windforsea.github.io/adesk-app/#help)도 사이트에 있습니다.
- 바뀐 내용은 [업데이트 내역](https://windforsea.github.io/adesk-app/updates.html)에 있습니다.

## 이 저장소

기본 브랜치(`main`)의 `adesk/` 폴더에 배포 버전마다 앱 소스를 기록합니다. 이 폴더는 동봉 Python 런타임을 제외합니다. 배포 사이트는 `gh-pages` 브랜치에 있습니다. 설치용 ZIP과 설치 파일은 릴리스에서 받을 수 있습니다.

## 라이선스

- ADesk는 [MIT 라이선스](LICENSE)를 따릅니다.
- 함께 배포하는 다른 소프트웨어의 라이선스는 이 저장소의 `adesk/data/licenses/THIRD_PARTY_NOTICES.md`에 있습니다.
- MIT 라이선스는 "ADesk" 이름을 쓸 권리를 주지 않습니다. 고친 판을 배포할 때는 다른 이름을 써 주세요.
- OpenAI·Codex는 OpenAI의 상표이고, Claude는 Anthropic의 상표이며, Gemini·Antigravity는 Google의 상표이며, Grok은 xAI의 상표입니다. ADesk는 이 회사들과 제휴 관계가 없습니다.

## 문의·협업

오류 신고, 기능 제안, 협업 제안은 [GitHub Issues](https://github.com/windforsea/adesk-app/issues) 또는 메일(windforsea@gmail.com)로 보내 주세요. 오류를 신고할 때 보낼 파일은 [문의·협업](https://windforsea.github.io/adesk-app/#contact)에 있습니다.

## 후원

[배포 사이트의 후원 영역](https://windforsea.github.io/adesk-app/#donate)에서 개발을 후원할 수 있습니다.
