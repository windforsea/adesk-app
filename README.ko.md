# ADesk

[English](README.md) | 한국어

**AI를 바꿔도, 하던 일은 이어집니다**

ADesk는 여러 AI 코딩 CLI를 한 창에서 쓰는 Windows 앱입니다. Claude와 세운 계획을 Codex에 맡겨도 다시 설명할 필요가 없습니다. 난이도와 남은 구독 한도로 AI를 추천하고, 사람이 승인하면 실행합니다.

구독 하나로도 시작할 수 있습니다. 구독을 더하면 맡길 AI 후보가 늘어납니다. Python 포함 앱 본체는 50MB 미만입니다.

https://github.com/user-attachments/assets/918a4258-9eb0-4321-854f-9ef9ebe8fa92

## 요점

| 요점 | 설명 |
| --- | --- |
| 다시 설명하지 않습니다 | 대화 기록·프로젝트 맵·공유 메모리에서 필요한 부분을 찾습니다. |
| 한도를 나눠 씁니다 | 난이도·벤치 점수·남은 한도로 맡길 AI를 추천합니다. |
| 결정은 사람이 합니다 | 고칠 범위를 승인하고 단계마다 결과를 확인합니다. |

## 주요 기능

- 한 대화에서 `@코덱스`·`@클로드`·`@안티`·`@그록`으로 AI를 부릅니다. 여러 AI를 함께 부르면 AI마다 따로 답합니다.
- 대화 위 할 일 칸에서 고칠 파일과 단계를 승인합니다. 프로젝트 맵은 파일별 역할을 전달합니다.
- 같은 폴더에서 선행 조건을 충족하고 수정 경로가 겹치지 않는 독립 단계를 신청 카드에서 함께 선택합니다. 논리 충돌은 따로 확인하세요.
- 워크트리 전용 방에서 별도 작업이나 GitHub PR을 검토합니다. 필요하면 로컬로 병합하며 자동으로 푸시하지 않습니다.
- AI별 대화 맥락을 확인하고 실행 중에 지시를 더하거나 멈춥니다.
- 보고 카드에서 검증 결과와 사용자 확인 항목을 읽습니다. View에서 결과를 열고 비교합니다. 수락한 단계는 Git에 남깁니다.
- 설정에서 한국어와 English 중 화면 언어를 고릅니다.
- 안드로이드 휴대폰 앱(1.0.5)과 다른 PC의 ADesk에서 내 PC에 원격 접속합니다.

## 잘 맞는 경우

- 여러 AI 구독의 한도를 나눠 쓰려는 사람
- 긴 작업을 여러 날, 여러 AI로 이어 가는 사람
- 고칠 범위를 먼저 보고 승인하려는 사람
- 코드를 잘 몰라도 결과 화면으로 확인하려는 사람

## 다른 도구가 맞는 경우

- macOS·Linux에서 쓰려는 사람
- 코드 편집기 안에서 직접 고치며 작업하는 사람
- 터미널만으로 작업하려는 사람
- 계획 승인 없이 끝까지 자동으로 돌리려는 사람

## 작업당 추정 비용

ADesk 중개는 앱이 실행 AI를 부르고 보고를 전달합니다. 외부 중개는 ADesk 밖에서 계획 AI 세션이 실행 AI에게 일을 넘기고 보고를 받아 다음 지시를 씁니다. 두 방식 모두 같은 계획서·맵·위임 스크립트를 썼습니다.

2026년 10월 11일부터 11월 14일까지 개발자 한 명이 PC 세 대에서 수행한 작업 328개를 분석했습니다. 아래 표는 그중 두 중개 방식의 작업당 추정 비용 중앙값입니다. 2026년 11월 10일 기준 제품 단가표로 환산했습니다. 실제 구독 청구액과는 별개의 수치입니다.

| 중개 방식 | 작업 수 | 작업당 중앙값 | 지휘 비용 중앙값 |
| --- | --- | --- | --- |
| ADesk 중개 | 104개 | US$1.55 | US$0.15 |
| 외부 중개 | 38개 | US$8.71 | US$2.83 |

지휘 비용은 실행 AI의 작업을 뺀, 지시와 보고 확인에 든 비용입니다. ADesk 중개는 중계 호출의 비용입니다. 외부 중개는 계획 AI 세션의 비용이며 계획 대화 비용이 들어 있습니다.

두 작업당 중앙값의 비율은 외부 중개가 5.62배였습니다. 5,000회 재표본으로 계산한 95% 부트스트랩 구간은 2.95~10.11배였습니다.

11월 작업만 비교하면 차이는 3.48배입니다. 10월의 외부 중개 작업 15개가 빠지면서 비교 대상이 달라졌습니다. 기간에 따라 차이의 크기는 바뀌지만, 두 비교 모두 ADesk 중개의 중앙값이 더 낮았습니다. 11월 표본은 ADesk 중개 96개, 외부 중개 23개이고 95% 구간은 1.73~11.43배입니다.

이 분석은 개발자 한 명의 기록이고 같은 과제를 비교하지 않았습니다. 새 모델 연결을 시험하다 실패한 실행이 있던 기간이며, 그런 실행을 따로 골라 빼지 않았습니다. 과제 크기와 실행 모델도 달라 차이 전부가 중개 방식의 효과는 아닙니다.

[운영 기록과 계산 방법](https://windforsea.github.io/adesk-app/#evidence)을 확인하세요.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://windforsea.github.io/adesk-app/assets/chat-main-dark.webp">
  <img src="https://windforsea.github.io/adesk-app/assets/chat-main-light.webp" alt="구현 진행 중인 ADesk 화면" width="800">
</picture>

## 기록과 개인정보

ADesk 개발자는 사용자 정보를 수집하지 않으며, 대화·코드·작업 기록을 받는 중앙 서버나 중계 서버를 운영하지 않습니다. 개인 방의 기록은 사용자의 프로젝트 폴더에만 저장합니다. 공용 방은 참여자끼리 기록을 공유합니다. AI 요청은 사용자가 고른 CLI가 각 AI 제공사로 직접 보냅니다. AI 제공사는 요청과 첨부 자료를 받습니다. 원격 접속은 등록한 기기만 내 PC에 연결하며, 직결이 어려울 때만 Tailscale 중계 서버를 암호화 통과합니다.

단계마다 다른 제공사의 AI를 고르면 한 제공사에 전달되는 작업 맥락을 나눌 수 있습니다.

[기능과 시연 보기](https://windforsea.github.io/adesk-app/#features)

## 설치

앱 본체 크기는 Python을 포함한 파일의 압축 전 합계입니다. 별도 CLI, WebView2와 사용자 데이터는 제외합니다.

- Windows 10·11 64비트에서 동작합니다. Python은 앱에 들어 있습니다.
- 코드에는 처음부터 macOS·Linux 분기를 반영했지만, 자식 프로세스 중단·데스크톱 창·설치·업데이트의 실제 환경 검증이 필요해 현재는 Windows만 우선 제공합니다([안내 보기](https://windforsea.github.io/adesk-app/#help-os)).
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
