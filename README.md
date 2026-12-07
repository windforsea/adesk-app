# ADesk

English | [한국어](README.ko.md)

When you use several AI coding CLIs, you track the task split, the remaining subscription limits, and the results yourself. ADesk is a Windows workspace that brings these three into one window. Connect your Codex, Claude, and Antigravity subscriptions, and decide the scope, cost, and results of the work you give to AI.

https://github.com/user-attachments/assets/ad8fe0d8-c5cb-41c5-a579-a7d6a5df2521

## Main features

- Call AIs with `@codex`, `@claude`, and `@agy` in one chat. When you call several AIs together, each AI answers separately.
- Approve the files and steps to change in the to-do area above the chat. The project map tells the AI what each file does.
- The app recommends the run AI by task difficulty and remaining usage. Check the chat context of each AI, and add instructions or stop during a run.
- Read the verification results and user checks on the report card. Open and compare results in View. Accepted steps are saved in Git.
- Choose 한국어 or English as the display language in Settings.
- For one developer, the median estimated cost per task was US$1.55 with the ADesk relay and US$8.71 with an external relay. See the conditions and limits in the [usage records](https://windforsea.github.io/adesk-app/en.html#evidence).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://windforsea.github.io/adesk-app/assets/chat-main-dark.webp">
  <img src="https://windforsea.github.io/adesk-app/assets/chat-main-light.webp" alt="ADesk chat screen during implementation" width="800">
</picture>

## Install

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

## Contact

Send bug reports, feature ideas, and collaboration proposals via [GitHub Issues](https://github.com/windforsea/adesk-app/issues) or email (windforsea@gmail.com). The files to attach to a bug report are listed in [Contact](https://windforsea.github.io/adesk-app/en.html#contact).

## Support

You can support development in the [Donate section of the site](https://windforsea.github.io/adesk-app/en.html#donate).
