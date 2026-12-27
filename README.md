# ADesk

English | [한국어](README.ko.md)

**Switch AIs. Keep the work going.**

ADesk is a Windows app for using several AI coding CLIs in one window. Hand a plan you made with Claude to Codex without explaining it again. ADesk recommends an AI based on task difficulty and remaining subscription limits, and runs it after you approve.

One subscription is enough to start. More subscriptions give you more AIs to choose from. The app is under 50 MB including Python.

https://github.com/user-attachments/assets/c5532638-5a91-4ef8-95fb-9e38ed11a9a6

## At a glance

| Point | What it means |
| --- | --- |
| No repeated explanations | ADesk finds what the AI needs in the chat history, project map, and shared memory. |
| Spread work across your limits | Get a recommendation based on difficulty, benchmark scores, and remaining limits. |
| You make the decisions | Approve what changes and check the result of each step. |

## Main features

- Call AIs with `@codex`, `@claude`, `@agy`, and `@grok` in one chat. When you call several AIs together, each AI answers separately.
- Approve the files and steps to change in the to-do area above the chat. The project map tells the AI what each file does.
- In the proposal card, select independent steps in the same folder once prerequisites are met and edit paths are disjoint. Check for logic conflicts separately.
- Review separate work or GitHub PRs in a worktree room. Merge locally without an automatic push.
- Check context per AI and add instructions or stop during a run.
- Read the verification results and user checks on the report card. Open and compare results in View. Accepted steps are saved in Git.
- Choose 한국어 or English as the display language in Settings.
- Connect to your PC remotely from the Android phone app (1.0.5) or from ADesk on another PC.

## A good fit

- People who want to spread work across the limits of several AI subscriptions
- People who carry long tasks across several days and several AIs
- People who want to see and approve the scope of changes first
- People who do not know code well and want to check results on screen

## Another tool fits better

- People who want to use macOS or Linux
- People who edit code themselves inside a code editor
- People who want to work only in a terminal
- People who want runs to go to the end automatically without plan approval

## Estimated cost per task

In the ADesk relay, the app calls the run AI and passes on its reports. In the external relay, a planning AI session outside ADesk gives work to the run AI, receives the report, and writes the next instruction. Both methods used the same plans, map, and delegation scripts.

We analyzed 328 tasks that one developer did on three PCs from October 11 to November 14, 2026. The table below shows the median estimated cost per task for the two relay methods. The costs use the product price list of November 10, 2026. They are not the same as the actual subscription charges.

| Relay method | Tasks | Median per task | Median coordination cost |
| --- | --- | --- | --- |
| ADesk relay | 104 | US$1.55 | US$0.15 |
| External relay | 38 | US$8.71 | US$2.83 |

Coordination cost is the cost of giving instructions and checking reports, without the run AI's work. For the ADesk relay, it is the cost of the relay calls. For the external relay, it is the cost of the planning AI session, which includes the planning chat.

The ratio of the two medians per task was 5.62 times higher for the external relay. The 95% bootstrap interval from 5,000 resamples was 2.95 to 10.11 times.

For November tasks only, the difference is 3.48 times. The compared set changed because 15 external relay tasks from October dropped out. The size of the difference changes with the period, but in both comparisons the ADesk relay had the lower median. The November sample has 96 ADesk relay tasks and 23 external relay tasks, and the 95% interval is 1.73 to 11.43 times.

This analysis comes from the records of one developer and does not compare the same tasks. The period had failed runs from testing new model connections, and those runs were not picked out and removed. Task size and run model also differed, so not all of the difference is the effect of the relay method.

See the [usage records](https://windforsea.github.io/adesk-app/en.html#evidence).

## Records and privacy

The ADesk developer does not collect user information and does not run a central or relay server that receives chats, code or work records. Private room records stay only in your project folder. Shared rooms share records among participants. The CLI you choose sends AI requests directly to each AI provider. AI providers receive prompts and attachments. Remote access connects only your registered devices to your PC, passing encrypted traffic through a Tailscale relay server only when a direct connection is unavailable.

When you choose an AI from a different provider for each step, you can split the work context that each provider receives.

[Explore features and demos](https://windforsea.github.io/adesk-app/en.html#features)

## Install

App size is the total uncompressed size of the app files, including Python. It excludes separate CLIs, WebView2 and user data.

- ADesk runs on Windows 10 and 11 64-bit. Python is included in the app.
- The codebase has included macOS and Linux branches from the start, but only Windows is released for now because child process tree termination, desktop window integration, installation, and updates need real-machine testing ([details](https://windforsea.github.io/adesk-app/en.html#help-os)).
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
