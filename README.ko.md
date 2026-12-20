# ADesk

[English](README.md) | 한국어

ADesk는 여러 AI 코딩 CLI를 한 창에 모읍니다. 여러 공급자의 구독 잔여 한도와 모델별 성능·비용을 고려해 실행 AI를 추천합니다. 자동 선택을 켜면 단계별로 배정합니다. 사용자가 수정 범위를 승인하면 앱이 검증 결과와 단계별 커밋을 관리합니다.

Windows에서 구독 하나로 시작할 수 있습니다. Python 포함 앱 본체는 50MB 미만입니다.

https://github.com/user-attachments/assets/c7d6f1b8-c44d-4391-9668-83fbbb330ac6

## AI CLI를 터미널에서 따로 쓸 때와 비교

| 터미널에서 따로 쓸 때 | ADesk |
| --- | --- |
| 창을 옮기며 AI마다 지시를 입력합니다. | 한 대화에서 @멘션으로 여러 AI를 부릅니다. |
| 작업을 나누고 수정할 파일을 지정합니다. | AI가 작성한 계획에서 단계와 수정할 파일을 승인합니다. |
| 구독별 잔여 한도를 확인하고 모델을 고릅니다. | 난이도와 벤치마크 결과, 남은 한도로 실행 AI를 추천합니다. 자동 선택을 켜면 단계별로 배정합니다. |
| 다음 AI에게 계획과 파일 정보를 전달합니다. | 앱이 단계별 지시와 파일 정보를 정리해 전달합니다. |
| 동시에 수정할 파일을 대조합니다. | 병렬 실행 전에 수정 경로가 겹치는지 확인합니다. |
| 완료 보고와 검사 결과를 대조합니다. | 중계 AI가 단계별 완료 보고와 검사 결과를 검토합니다. |
| 각 터미널에서 결과를 확인하고 커밋합니다. | 보고 카드에서 검증 결과를 확인합니다. 앱은 수락한 단계를 Git에 커밋합니다. |

## 주요 기능

- 한 대화에서 `@코덱스`·`@클로드`·`@안티`로 AI를 부릅니다. 여러 AI를 함께 부르면 AI마다 따로 답합니다.
- 대화 위 할 일 칸에서 고칠 파일과 단계를 승인합니다. 프로젝트 맵은 파일별 역할을 전달합니다.
- 같은 폴더에서 선행 조건을 충족하고 수정 경로가 겹치지 않는 독립 단계를 신청 카드에서 함께 선택합니다. 논리 충돌은 따로 확인하세요.
- 워크트리 전용 방에서 별도 작업이나 GitHub PR을 검토합니다. 필요하면 로컬로 병합하며 자동으로 푸시하지 않습니다.
- AGENT 패널에서 브라우저 에이전트에게 본 화면 탭의 계획서를 열어 달라고 요청합니다.
- AI별 대화 맥락을 확인하고 실행 중에 지시를 더하거나 멈춥니다.
- 보고 카드에서 검증 결과와 사용자 확인 항목을 읽습니다. View에서 결과를 열고 비교합니다. 수락한 단계는 Git에 남깁니다.
- 설정에서 한국어와 English 중 화면 언어를 고릅니다.

## 작업당 추정 비용

개발자 한 명이 PC 세 대에서 수행한 작업 328개 중 두 중개 방식의 기록을 비교했습니다. 2026년 10월 11일부터 11월 14일까지의 작업을 11월 10일 단가로 환산했습니다. 작업당 중앙값은 ADesk 중개 104건에서 US$1.55, 외부 중개 38건에서 US$8.71이었습니다.

두 집단의 과제가 달라 절감률을 단정할 수 없습니다. 추정 비용과 실제 구독 청구액은 별개입니다. [운영 기록과 계산 방법](https://windforsea.github.io/adesk-app/#evidence)을 확인하세요.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://windforsea.github.io/adesk-app/assets/chat-main-dark.webp">
  <img src="https://windforsea.github.io/adesk-app/assets/chat-main-light.webp" alt="구현 진행 중인 ADesk 화면" width="800">
</picture>

## 화면 접근과 기록

에이전트는 PC 전체 화면을 공유하지 않고 ADesk 본 화면 탭에서 작업합니다. 앱이 관리하는 확장의 새 탭·새 창 요청은 기존 본 화면 탭으로 연결합니다. 본 화면 탭을 찾지 못하거나 직접 지정한 확장에서는 이 연결을 보장하지 않습니다.

ADesk는 원격 접속 기능을 직접 만들지 않습니다. 바깥에서 ADesk를 조작하는 길은 사용자가 고른 브라우저 에이전트뿐입니다(공용 방을 열지 않은 경우). 원격 접속의 인증과 보안은 그 에이전트 서비스가 관리합니다. 개인 개발자가 만든 원격 서버 대신 전문 보안 조직이 운영하는 통로를 쓰기 위한 설계입니다.

ADesk 개발자는 사용자 정보를 수집하지 않으며, 대화·코드·작업 기록을 받는 중앙 서버나 중계 서버를 운영하지 않습니다. 개인 방의 기록은 사용자의 프로젝트 폴더에만 저장합니다. 공용 방은 참여자끼리 기록을 공유합니다. AI 요청은 사용자가 고른 CLI가 각 AI 제공사로 직접 보냅니다. AI 제공사는 요청과 첨부 자료를 받습니다.

단계마다 다른 제공사의 AI를 고르면 한 제공사에 전달되는 작업 맥락을 나눌 수 있습니다.

[기능과 시연 보기](https://windforsea.github.io/adesk-app/#features)

## 설치

앱 본체 크기는 Python을 포함한 파일의 압축 전 합계입니다. 별도 CLI, WebView2와 사용자 데이터는 제외합니다.

- Windows 10·11 64비트에서 동작합니다. Python은 앱에 들어 있습니다.
- 코드에는 처음부터 macOS·Linux 분기를 반영했지만, 자식 프로세스 중단·데스크톱 창·설치·업데이트의 실제 환경 검증이 필요해 현재는 Windows만 우선 제공합니다([안내 보기](https://windforsea.github.io/adesk-app/#help-os)).
- Codex·Claude·Antigravity 가운데 하나만 구독해도 됩니다.
- [배포 사이트](https://windforsea.github.io/adesk-app/)에서 `ADesk-Setup.exe`를 내려받아 실행합니다. [설치 방법](https://windforsea.github.io/adesk-app/#install)과 [문제 해결](https://windforsea.github.io/adesk-app/#help)도 사이트에 있습니다.
- 바뀐 내용은 [업데이트 내역](https://windforsea.github.io/adesk-app/updates.html)에 있습니다.

## 이 저장소

기본 브랜치(`main`)의 `adesk/` 폴더에 배포 버전마다 앱 소스를 기록합니다. 이 폴더는 동봉 Python 런타임을 제외합니다. 배포 사이트는 `gh-pages` 브랜치에 있습니다. 설치용 ZIP과 설치 파일은 릴리스에서 받을 수 있습니다.

## 라이선스

- ADesk는 [MIT 라이선스](LICENSE)를 따릅니다.
- 함께 배포하는 다른 소프트웨어의 라이선스는 이 저장소의 `adesk/data/licenses/THIRD_PARTY_NOTICES.md`에 있습니다.
- MIT 라이선스는 "ADesk" 이름을 쓸 권리를 주지 않습니다. 고친 판을 배포할 때는 다른 이름을 써 주세요.
- OpenAI·Codex는 OpenAI의 상표이고, Claude는 Anthropic의 상표이며, Gemini·Antigravity는 Google의 상표입니다. ADesk는 이 회사들과 제휴 관계가 없습니다.

<details>
<summary>AI 코딩 도구 6종의 작업 방식 비교</summary>

2026년 12월 20일 기준입니다. ADesk는 소스에서, 다른 제품은 공개 자료에서 확인했습니다. ✓는 해당 기능을 확인했다는 뜻입니다. —는 자료에서 확인하지 못했다는 뜻입니다. 일부만 일치하면 확인한 동작을 적었습니다.

### 6개 제품의 기능 비교

| 기능 | ADesk | Orca | Herdr TUI | Claude Code | Cursor | Codex |
| --- | --- | --- | --- | --- | --- | --- |
| 지원 운영체제 | Windows | W·M·L | W·M·L | W·M·L¹ | W·M·L | W·M·L |
| 내장 코드 편집기 | — | ✓ | — | ✓ | ✓ | — |
| 터미널(TUI)·CLI 단독 운영 | — | 서버 CLI | TUI | CLI | CLI | CLI |
| 여러 공급자의 AI CLI 통합 | ✓ | ✓ | ✓ | — | — | — |
| Git 워크트리 병렬 작업 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 난이도·성능·비용에 따른 자동 배정 | 벤치 추천 | — | — | 계획·실행 전환 | Router² | — |
| 여러 구독의 잔여 한도를 배정에 반영 | ✓ | 한도 표시 | — | — | — | — |
| 단계별 파일 승인·병렬 실행 전 경로 중복 검사 | ✓ | 결정 승인 | — | — | — | — |
| 완료 보고 검토·수락 시 자동 커밋 | ✓ | — | — | — | — | — |

W는 Windows, M은 macOS, L은 Linux입니다. ¹ Claude의 Linux 앱은 베타입니다. Codex의 운영체제는 ChatGPT 데스크톱 앱 기준입니다. CLI 행은 그래픽 앱 없이 작업하는 방법을 비교합니다. Orca CLI는 실행 중인 Orca에 연결합니다.

ADesk는 벤치 추천과 자동 선택을 켜면 단계별로 실행 AI를 배정합니다. Claude Code의 opusplan은 계획과 실행에 다른 모델을 씁니다. ² Cursor Teams·Enterprise의 Auto에서 Balance나 Intelligence를 선택하면 요청 난이도에 따라 모델을 고릅니다.

### 여러 AI CLI를 함께 쓸 때

| 항목 | ADesk | Orca | Herdr TUI |
| --- | --- | --- | --- |
| 지원 운영체제 | Windows | Windows·macOS·Linux | Windows·macOS·Linux |
| 작업 배정 | 단계별 후보를 추천합니다. 자동 선택을 켜면 앱이 배정합니다. | 조율자가 선행 작업과 실행자를 지정합니다. | 스크립트나 다른 에이전트가 작업을 맡깁니다. |
| 모델 선택 | 난이도별 벤치 점수와 과제당 비용을 비교합니다. | 실행자마다 모델과 사고 수준을 지정할 수 있습니다. | 터미널에서 사용할 CLI와 실행 명령을 정합니다. |
| 구독 한도 | 잔여량에 따라 후보를 제외하거나 순위를 조정합니다. | 여러 공급자의 한도와 초기화 시각을 표시하고 경고합니다. | 사용량 표시 확장 사례가 있습니다. |
| 병렬 작업 | 같은 폴더에서 수정 경로를 대조합니다. 별도 워크트리도 지원합니다. | 워크트리로 격리하고 작업 간 선행 관계를 지정합니다. | 터미널을 나누고 CLI로 워크트리를 만듭니다. |
| 결과 검토 | 중계 AI가 보고를 검토합니다. 앱은 수락한 단계를 Git에 커밋합니다. | 작업 상태와 변경 내용을 검토하고 결정이 필요할 때 진행을 보류합니다. | 에이전트 상태를 조회하고 결과를 모읍니다. |
| 선택 기준 | 여러 구독에 일을 나누고 단계별로 승인할 때 | 워크트리별로 에이전트와 변경 내용을 관리할 때 | 터미널에서 여러 에이전트를 직접 제어할 때 |

ADesk는 병렬 실행 전에 수정 경로를 비교합니다. 서로 다른 파일 사이의 논리 충돌은 따로 검토하세요.

### 확인 자료

- ADesk · [소스](https://github.com/windforsea/adesk-app)
- Orca · [설치](https://orca.dev/docs/install) · [편집기](https://orca.dev/docs/editing/monaco) · [CLI](https://orca.dev/docs/cli/overview) · [작업조율](https://orca.dev/docs/cli/orchestration) · [한도](https://orca.dev/docs/agents/usage-tracking)
- Herdr TUI · [설치](https://herdr.dev/tui/docs/install/) · [명령](https://herdr.dev/tui/docs/cli-reference/) · [자동화](https://herdr.dev/tui/docs/agent-automation/) · [확장](https://herdr.dev/gallery/?type=mods)
- Claude Code · [앱](https://code.claude.com/docs/en/desktop) · [CLI](https://code.claude.com/docs/en/overview) · [모델](https://code.claude.com/docs/en/model-config)
- Cursor · [설치](https://cursor.com/en-US/download) · [CLI](https://cursor.com/cli) · [Router](https://cursor.com/guides/model-routing) · [워크트리](https://cursor.com/blog/agent-best-practices)
- Codex · [앱](https://developers.openai.com/codex/app/) · [CLI](https://developers.openai.com/codex/cli/) · [워크트리](https://developers.openai.com/codex/app/worktrees/)

[바뀐 내용은 출처와 함께 알려 주세요.](https://github.com/windforsea/adesk-app/issues)

</details>

## 문의·협업

오류 신고, 기능 제안, 협업 제안은 [GitHub Issues](https://github.com/windforsea/adesk-app/issues) 또는 메일(windforsea@gmail.com)로 보내 주세요. 오류를 신고할 때 보낼 파일은 [문의·협업](https://windforsea.github.io/adesk-app/#contact)에 있습니다.

## 후원

[배포 사이트의 후원 영역](https://windforsea.github.io/adesk-app/#donate)에서 개발을 후원할 수 있습니다.
