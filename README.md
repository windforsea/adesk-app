# ADesk

English | [한국어](README.ko.md)

**Supported app languages** · 한국어 · English · 日本語 · 简体中文 · Español

**Switch AIs. Keep the work going.**

ADesk is a Windows AI coding app that makes your subscription limits last. No AI spends your limits waiting on another AI. The app does the waiting, and once planning is done it passes on the plan instead of the long conversation. Hand a plan you made with Claude to Codex without explaining it again.

One subscription is enough to start. More subscriptions give you more AIs to choose from. The app is compact even with Python included.

https://github.com/user-attachments/assets/c5532638-5a91-4ef8-95fb-9e38ed11a9a6

## At a glance

| Point | What it means |
| --- | --- |
| No repeated explanations | ADesk finds what the AI needs in the chat history, project map, and shared memory. |
| Spread work across your limits | Get a recommendation based on difficulty, benchmark scores, and remaining limits. |
| You make the decisions | Approve what changes and check the result of each step. |

## Fewer fixes, and each fix costs less

**90%** of plan steps ended in one run, and **98%** were accepted after the relay AI's review and any fixes. Outside the app, an expensive lead AI rereads its long chat and gives new instructions whenever something needs fixing. In ADesk, the app passes on the plan and the reports, and a relay AI only reviews the result.

| Item | Common method | ADesk | Difference |
| --- | --- | --- | --- |
| Instruction and report tokens per task | AI relays directly, 11.45M | 0.25M | **1/45** |
| Estimated cost per task | AI relays directly, US$8.71 | US$1.55 | **1/5.6** |
| Estimated cost per task | AI supervises directly, US$4.40 | US$1.55 | **1/2.8** |
| Lead AI cost in tasks with rework | AI supervises directly, US$6.16 | US$0.46 | **1/13** |
| Done in one run | AI instructs directly, 81% | Plan steps, 90% | **9 points higher** |
| Project map | AI searches the map, 2.42M tokens | Only the needed lines, 1.40M tokens | **42% fewer** |
| Right answers found in past chats | Word-count search, 45.5% | 69.2% | **1.5×** |
| Input to find one right past answer | grep search, about 18K tokens | about 7K tokens | **1/2.5** |
| Processes left after a stop (when a program in the middle ended first) | Stopped in Claude CLI, left running 8 of 8 times | Stopped 8 of 8 times | **None left** |

- These are one developer's records and tests. Tokens, costs, and completion rates do not compare the same tasks, so not all of the difference is the effect of ADesk.
- Costs are estimates based on the product price list of November 10, 2026. They are not the actual subscription charges.
- When an AI relays directly, its instruction and report tokens include the planning chat. The map was measured once per condition.

See the [usage records](https://windforsea.github.io/adesk-app/en.html#evidence) for sample sizes and methods.

## Main features

- Call AIs with `@codex`, `@claude`, `@agy`, and `@grok` in one chat. When you call several AIs together, each AI answers separately.
- Connect to your PC remotely from the Android phone app (1.0.6) or from ADesk on another PC. When you are away, get phone notifications for approvals, questions, failures, and completed work, and reply right away.
- Approve the files and steps to change in the to-do area above the chat. The project map tells the AI what each file does.
- In the proposal card, select independent steps in the same folder once prerequisites are met and edit paths are disjoint. Check for logic conflicts separately.
- Review separate work or GitHub PRs in a worktree room. Merge locally without an automatic push.
- Check context per AI and add instructions or stop during a run.
- Read the verification results and user checks on the report card. Open and compare results in View. Accepted steps are saved in Git.
- Change the app’s display language in Settings.

## A good fit

- People who want to spread work across the limits of several AI subscriptions
- People who carry long tasks across several days and several AIs
- People who want to see and approve the scope of changes first
- People who do not know code well and want to check results on screen

## Another tool fits better

- People who need a stable macOS or Linux build tested on real machines
- People who edit code themselves inside a code editor
- People who want to work only in a terminal
- People who want runs to go to the end automatically without plan approval

## Records and privacy

The ADesk developer does not collect user information and does not run a central or relay server that receives chats, code or work records. Private room records stay only in your project folder. Shared rooms share records among participants. The CLI you choose sends AI requests directly to each AI provider. AI providers receive prompts and attachments. Remote access connects only your registered devices to your PC, passing encrypted traffic through a Tailscale relay server only when a direct connection is unavailable.

When you choose an AI from a different provider for each step, you can split the work context that each provider receives.

[Explore features and demos](https://windforsea.github.io/adesk-app/en.html#features)

## Install

App size is the total uncompressed size of the app files, including Python. It excludes separate CLIs, WebView2 and user data.

- ADesk runs on Windows 10 and 11 64-bit. Python is included in the app.
- macOS (Apple silicon) and Linux (x86_64) are available in Beta. The developer has no Mac or Linux PC, so only automated tests were run (macOS 15, Ubuntu 22.04, 24.04, and 26.04). ADesk has not been used on real machines yet. If you try it, please tell us how it went on [GitHub Issues](https://github.com/windforsea/adesk-app/issues). Install with `curl -fsSL https://github.com/windforsea/adesk-app/releases/download/v0.16.2/install.sh | sh` ([macOS·Linux install](https://windforsea.github.io/adesk-app/en.html#install-unix)). macOS and Linux builds can include later fixes even under the same version number, and their source is inside the install package.
- One subscription to Codex, Claude, Antigravity, or Grok is enough.
- Download and run `ADesk-Setup.exe` from the [site](https://windforsea.github.io/adesk-app/en.html). The [install guide](https://windforsea.github.io/adesk-app/en.html#install) and [troubleshooting](https://windforsea.github.io/adesk-app/en.html#help) are also on the site.
- See the changes in the [update history](https://windforsea.github.io/adesk-app/updates.en.html).
- At the first start, the app sets the display language from the Windows display language. You can change it in Settings.

## This repository

The `adesk/` folder on the default branch (`main`) records the app source for each release. This folder excludes the bundled Python runtime. The distribution site lives on the `gh-pages` branch. The installation ZIP and installer are available as release assets.

## License

- ADesk is under the [MIT License](LICENSE).
- The licenses of other software distributed with ADesk are in `adesk/data/licenses/THIRD_PARTY_NOTICES.md` in this repository.
- The MIT License does not give the right to use the name "ADesk". If you distribute a changed version, use a different name.
- OpenAI and Codex are trademarks of OpenAI, Claude is a trademark of Anthropic, Gemini and Antigravity are trademarks of Google, and Grok is a trademark of xAI. ADesk is not affiliated with these companies.

## Contact

Send bug reports, feature ideas, and collaboration proposals via [GitHub Issues](https://github.com/windforsea/adesk-app/issues) or email (windforsea@gmail.com). The files to attach to a bug report are listed in [Contact](https://windforsea.github.io/adesk-app/en.html#contact).

## Support

You can support development in the [Donate section of the site](https://windforsea.github.io/adesk-app/en.html#donate).
