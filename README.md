# ADesk

English | [한국어](README.ko.md)

ADesk brings AI coding CLIs into one workspace. It recommends an AI based on remaining subscription limits across providers, model performance and cost. Turn on automatic selection to assign an AI to each step. You approve the scope. ADesk tracks verification results and commits accepted steps.

Start on Windows with one subscription. The app is under 50 MB including Python.

https://github.com/user-attachments/assets/ad8fe0d8-c5cb-41c5-a579-a7d6a5df2521

## Compared with separate AI CLIs in terminals

| Separate CLIs in terminals | ADesk |
| --- | --- |
| Switch terminals to give each AI instructions. | Use @mentions to call several AIs in one chat. |
| Break down the work and specify which files to edit. | Approve the steps and files in the plan the AI drafts. |
| Check each subscription’s remaining limits and pick a model. | ADesk recommends an AI based on difficulty, benchmarks and remaining limits. Enable automatic selection to assign one per step. |
| Pass the plan and file details to the next AI. | ADesk prepares instructions and file details for each step. |
| Compare file lists before starting parallel tasks. | ADesk checks for overlapping edit paths before steps run together. |
| Compare each completion report with the checks. | The relay AI reviews the report and check results for each step. |
| Review results in each terminal and commit the changes. | Check verification results on the report card. ADesk commits each accepted step to Git. |

## Main features

- Call AIs with `@codex`, `@claude`, and `@agy` in one chat. When you call several AIs together, each AI answers separately.
- Approve the files and steps to change in the to-do area above the chat. The project map tells the AI what each file does.
- In the proposal card, select independent steps in the same folder once prerequisites are met and edit paths are disjoint. Check for logic conflicts separately.
- Review separate work or GitHub PRs in a worktree room. Merge locally without an automatic push.
- Ask a browser agent in the AGENT panel to open a plan in the main tab.
- Check context per AI and add instructions or stop during a run.
- Read the verification results and user checks on the report card. Open and compare results in View. Accepted steps are saved in Git.
- Choose 한국어 or English as the display language in Settings.

## Estimated cost per task

Of 328 tasks one developer ran on three PCs from October 11 to November 14, 2026, we compared two groups using November 10 unit prices. The median estimate was US$1.55 for 104 tasks with the ADesk relay and US$8.71 for 38 tasks with an external relay.

The groups ran different tasks, so these estimates cannot establish a savings rate. They do not measure subscription charges. See the [usage records](https://windforsea.github.io/adesk-app/en.html#evidence).

## Screen access and records

The browser agent works in the main ADesk tab without sharing your entire desktop. ADesk redirects new tab and window requests from app-managed extensions to that tab. Redirection may not apply if the tab is missing or you selected an extension folder directly.

ADesk does not build its own remote access feature. The only way to control ADesk from outside is the browser agent you choose (unless you open a shared room). That agent service manages authentication and security for remote access. This design uses a channel run by a dedicated security team instead of a remote server built by an individual developer.

The ADesk developer does not collect user information and does not run a central or relay server that receives chats, code or work records. Private room records stay only in your project folder. Shared rooms share records among participants. The CLI you choose sends AI requests directly to each AI provider. AI providers receive prompts and attachments.

When you choose an AI from a different provider for each step, you can split the work context that each provider receives.

[Explore features and demos](https://windforsea.github.io/adesk-app/en.html#features)

## Install

App size is the total uncompressed size of the app files, including Python. It excludes separate CLIs, WebView2 and user data.

- ADesk runs on Windows 10 and 11 64-bit. Python is included in the app.
- The codebase has included macOS and Linux branches from the start, but only Windows is released for now because child process tree termination, desktop window integration, installation, and updates need real-machine testing ([details](https://windforsea.github.io/adesk-app/en.html#help-os)).
- One subscription to Codex, Claude, or Antigravity is enough.
- Download and run `ADesk-Setup.exe` from the [site](https://windforsea.github.io/adesk-app/en.html). The [install guide](https://windforsea.github.io/adesk-app/en.html#install) and [troubleshooting](https://windforsea.github.io/adesk-app/en.html#help) are also on the site.
- See the changes in the [update history](https://windforsea.github.io/adesk-app/updates.en.html).
- At the first start, the app sets the display language from the Windows display language. You can change it in Settings.

## This repository

The `adesk/` folder on the default branch (`main`) records the app source for each release. This folder excludes the bundled Python runtime. The distribution site lives on the `gh-pages` branch. The installation ZIP and installer are available as release assets.

## License

- ADesk is under the [MIT License](LICENSE).
- The licenses of other software distributed with ADesk are in `adesk/data/licenses/THIRD_PARTY_NOTICES.md` in this repository.
- The MIT License does not give the right to use the name "ADesk". If you distribute a changed version, use a different name.
- OpenAI and Codex are trademarks of OpenAI, Claude is a trademark of Anthropic, and Gemini and Antigravity are trademarks of Google. ADesk is not affiliated with these companies.

<details>
<summary>Compare workflows across six AI coding tools</summary>

Checked December 20, 2026 using ADesk source code and public documentation for the other tools. ✓ means confirmed. — means unconfirmed in the sources below. Text describes the specific behavior we found.

### Features across six tools

| Feature | ADesk | Orca | Herdr TUI | Claude Code | Cursor | Codex |
| --- | --- | --- | --- | --- | --- | --- |
| Operating systems | Windows | W·M·L | W·M·L | W·M·L¹ | W·M·L | W·M·L |
| Built-in code editor | — | ✓ | — | ✓ | ✓ | — |
| Standalone TUI or CLI | — | Server CLI | TUI | CLI | CLI | CLI |
| Manage multiple providers’ CLIs | ✓ | ✓ | ✓ | — | — | — |
| Parallel Git worktrees | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Route by difficulty, performance and cost | Benchmarks | — | — | Plan vs. run | Router² | — |
| Use remaining quotas across subscriptions to assign work | ✓ | Quota display | — | — | — | — |
| Approve files per step and check for overlapping paths before parallel runs | ✓ | Decision gates | — | — | — | — |
| Review completion reports and auto-commit on acceptance | ✓ | — | — | — | — | — |

W = Windows, M = macOS, L = Linux. ¹ Claude for Linux is in beta. Codex platforms refer to the ChatGPT desktop app. The CLI row covers work without a graphical app. The Orca CLI connects to a running Orca instance.

ADesk assigns an AI per step with benchmark recommendations and automatic selection enabled. Claude Code’s opusplan uses different models for planning and execution. ² On Cursor Teams and Enterprise, Auto routes requests by complexity in Balance and Intelligence modes.

### Managing multiple AI CLIs

| Workflow | ADesk | Orca | Herdr TUI |
| --- | --- | --- | --- |
| Operating systems | Windows | Windows, macOS, Linux | Windows, macOS, Linux |
| Assignment | Get a recommendation per step or enable automatic selection. | A coordinator specifies dependencies and dispatches workers. | Scripts or other agents delegate tasks. |
| Model choice | Compare benchmark scores and cost per task for each difficulty level. | Set the model and reasoning effort per worker. | Choose the CLI and launch command for each terminal. |
| Subscription limits | Remaining quotas affect eligibility and ranking. | Track limits, reset times and alerts across providers. | Community extensions can display usage. |
| Parallel work | Check paths in a shared folder or use separate worktrees. | Isolate work in worktrees and set task dependencies. | Split terminal panes and create worktrees from the CLI. |
| Review | A relay AI reviews reports. ADesk commits accepted steps to Git. | Inspect task status and diffs. Decision gates can pause work. | Query agent status and collect results. |
| When to choose it | Distribute work across subscriptions and approve each step. | Manage agents and changes by worktree. | Control multiple agents directly from the terminal. |

ADesk checks edit paths before parallel runs. Review cross-file logic separately.

### Sources

- ADesk · [Source](https://github.com/windforsea/adesk-app)
- Orca · [Install](https://orca.dev/docs/install) · [Editor](https://orca.dev/docs/editing/monaco) · [CLI](https://orca.dev/docs/cli/overview) · [Orchestration](https://orca.dev/docs/cli/orchestration) · [Quotas](https://orca.dev/docs/agents/usage-tracking)
- Herdr TUI · [Install](https://herdr.dev/tui/docs/install/) · [Commands](https://herdr.dev/tui/docs/cli-reference/) · [Automation](https://herdr.dev/tui/docs/agent-automation/) · [Gallery](https://herdr.dev/gallery/?type=mods)
- Claude Code · [Desktop](https://code.claude.com/docs/en/desktop) · [CLI](https://code.claude.com/docs/en/overview) · [Models](https://code.claude.com/docs/en/model-config)
- Cursor · [Install](https://cursor.com/en-US/download) · [CLI](https://cursor.com/cli) · [Router](https://cursor.com/guides/model-routing) · [Worktrees](https://cursor.com/blog/agent-best-practices)
- Codex · [Desktop](https://developers.openai.com/codex/app/) · [CLI](https://developers.openai.com/codex/cli/) · [Worktrees](https://developers.openai.com/codex/app/worktrees/)

[Please report corrections with a source.](https://github.com/windforsea/adesk-app/issues)

</details>

## Contact

Send bug reports, feature ideas, and collaboration proposals via [GitHub Issues](https://github.com/windforsea/adesk-app/issues) or email (windforsea@gmail.com). The files to attach to a bug report are listed in [Contact](https://windforsea.github.io/adesk-app/en.html#contact).

## Support

You can support development in the [Donate section of the site](https://windforsea.github.io/adesk-app/en.html#donate).
