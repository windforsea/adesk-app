# ADesk

한국어 | [English](#english)

AI 코딩 CLI를 여러 개 쓰면 작업 나누기, 남은 구독 한도, 결과 확인을 사람이 따로 챙겨야 합니다. ADesk는 이 세 가지를 한 창에 모은 Windows 작업 환경입니다. Codex·Claude·Antigravity 구독을 연결하고, AI에게 맡기는 범위·비용·결과를 사람이 정합니다.

https://github.com/user-attachments/assets/c7d6f1b8-c44d-4391-9668-83fbbb330ac6

## 주요 기능

- 한 대화에서 `@코덱스`·`@클로드`·`@안티`로 AI를 부릅니다. 여러 AI를 함께 부르면 AI마다 따로 답합니다.
- 대화 위 할 일 칸에서 고칠 파일과 단계를 승인합니다. 프로젝트 맵은 파일별 역할을 전달합니다.
- 작업 난이도와 남은 한도로 실행 AI를 추천합니다. AI별 대화 맥락을 확인하고 실행 중에 지시를 더하거나 멈춥니다.
- 보고 카드에서 검증 결과와 사용자 확인 항목을 읽습니다. View에서 결과를 열고 비교합니다. 수락한 단계는 Git에 남깁니다.
- 설정에서 한국어와 English 중 화면 언어를 고릅니다.
- 개발자 한 명의 작업당 추정 비용 중앙값은 ADesk 중개 US$1.55, 외부 중개 US$8.71이었습니다. 비교 조건과 한계는 [운영 기록](https://windforsea.github.io/adesk-app/#evidence)에서 확인하세요.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://windforsea.github.io/adesk-app/assets/chat-main-dark.webp">
  <img src="https://windforsea.github.io/adesk-app/assets/chat-main-light.webp" alt="구현 진행 중인 ADesk 화면" width="800">
</picture>

## 설치

- Windows 10·11 64비트에서 동작합니다. Python은 앱에 들어 있습니다.
- Codex·Claude·Antigravity 가운데 하나만 구독해도 됩니다.
- [배포 사이트](https://windforsea.github.io/adesk-app/)에서 `ADesk-Setup.exe`를 내려받아 실행합니다. 설치 방법과 문제 해결도 사이트에 있습니다.
- 바뀐 내용은 [업데이트 내역](https://windforsea.github.io/adesk-app/updates.html)에 있습니다.

## 이 저장소

기본 브랜치(`main`)의 `adesk/` 폴더에 배포 버전마다 앱 소스를 기록합니다. 이 폴더는 동봉 Python 런타임을 제외합니다. 배포 사이트는 `gh-pages` 브랜치에 있습니다. 설치용 ZIP과 설치 파일은 릴리스에서 받을 수 있습니다.

## 라이선스

- ADesk는 [MIT 라이선스](LICENSE)를 따릅니다.
- 함께 배포하는 다른 소프트웨어의 라이선스는 이 저장소의 `adesk/data/licenses/THIRD_PARTY_NOTICES.md`에 있습니다.
- MIT 라이선스는 "ADesk" 이름을 쓸 권리를 주지 않습니다. 고친 판을 배포할 때는 다른 이름을 써 주세요.
- OpenAI·Codex는 OpenAI의 상표이고, Claude는 Anthropic의 상표이며, Gemini·Antigravity는 Google의 상표입니다. ADesk는 이 회사들과 제휴 관계가 없습니다.

## 문의·협업

오류 신고, 기능 제안, 협업 제안은 메일(windforsea@gmail.com)로 보내 주세요. 오류를 신고할 때 보낼 파일은 [문의·협업](https://windforsea.github.io/adesk-app/#contact)에 있습니다.

## 후원

[배포 사이트의 후원 영역](https://windforsea.github.io/adesk-app/#donate)에서 개발을 후원할 수 있습니다.

## English

When you use several AI coding CLIs, you track the task split, the remaining subscription limits, and the results yourself. ADesk is a Windows workspace that brings these three into one window. Connect your Codex, Claude, and Antigravity subscriptions, and decide the scope, cost, and results of the work you give to AI.

https://github.com/user-attachments/assets/ad8fe0d8-c5cb-41c5-a579-a7d6a5df2521

### Main features

- Call AIs with `@codex`, `@claude`, and `@agy` in one chat. When you call several AIs together, each AI answers separately.
- Approve the files and steps to change in the to-do area above the chat. The project map tells the AI what each file does.
- The app recommends the run AI by task difficulty and remaining usage. Check the chat context of each AI, and add instructions or stop during a run.
- Read the verification results and user checks on the report card. Open and compare results in View. Accepted steps are saved in Git.
- Choose 한국어 or English as the display language in Settings.
- For one developer, the median estimated cost per task was US$1.55 with the ADesk relay and US$8.71 with an external relay. See the conditions and limits in the [usage records](https://windforsea.github.io/adesk-app/en.html#evidence).

### Install

- ADesk runs on Windows 10 and 11 64-bit. Python is included in the app.
- One subscription to Codex, Claude, or Antigravity is enough.
- Download and run `ADesk-Setup.exe` from the [site](https://windforsea.github.io/adesk-app/en.html). The [install guide](https://windforsea.github.io/adesk-app/en.html#install) and [troubleshooting](https://windforsea.github.io/adesk-app/en.html#help) are also on the site.
- See the changes in the [update history](https://windforsea.github.io/adesk-app/updates.en.html).
- At the first start, the app sets the display language from the Windows display language. You can change it in Settings.

### This repository

The `adesk/` folder on the default branch (`main`) records the app source for each release. This folder excludes the bundled Python runtime. The distribution site lives on the `gh-pages` branch. The installation ZIP and installer are available as release assets.

### License

- ADesk is under the [MIT License](LICENSE).
- The licenses of other software distributed with ADesk are in `adesk/data/licenses/THIRD_PARTY_NOTICES.md` in this repository.
- The MIT License does not give the right to use the name "ADesk". If you distribute a changed version, use a different name.
- OpenAI and Codex are trademarks of OpenAI, Claude is a trademark of Anthropic, and Gemini and Antigravity are trademarks of Google. ADesk is not affiliated with these companies.

### Contact

Send bug reports, feature ideas, and collaboration proposals by email (windforsea@gmail.com). The files to attach to a bug report are listed in [Contact](https://windforsea.github.io/adesk-app/en.html#contact).

### Support

You can support development in the [Donate section of the site](https://windforsea.github.io/adesk-app/en.html#donate).
