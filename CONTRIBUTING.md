# SPIKE 2 VPX — Community Developer & Contribution Guide

**From your first GitHub account to your first pull request.**  
Windows x64 • Beginner friendly • AI-assisted or traditional development

Welcome to [SPIKE 2 VPX](https://github.com/ajbergh/spike2-vpx). You do not need to be a professional programmer. PinCab, VPX, DOF, audio, display and VR experience are valuable. Start with a documentation correction, a reproducible bug or a focused feature. This guide targets SPIKE 2 VPX 0.9.0-beta2. Use the current branch's development docs and VERSION if they change.

![The contribution lifecycle: account, tools, fork, clone, branch, code, test, commit, push and PR](assets/contributing/workflow.svg)

## 1. Understand Git and GitHub

| Term | Meaning |
|---|---|
| Git | Tracks source changes and history locally. |
| GitHub | Hosts repositories and collaboration. |
| Repository | Source code, docs and history. |
| Fork | Your personal GitHub copy of a repository. |
| Clone | Local copy with Git history. |
| Branch | An isolated line of development. |
| Commit | A saved set of changes with a message. |
| Push / pull | Upload commits / download and integrate commits. |
| Pull request (PR) | Proposal to merge changes into another branch or repository. |
| CI | Continuous integration: automated validation. |
| Merge | Incorporate approved changes. |
| Origin / upstream | Your fork / the official project. |

![How upstream, your fork and your local clone relate](assets/contributing/fork.svg)

You can experiment safely in your own fork and branch. Nothing changes the official project until a maintainer merges your PR.

## 2. Create a GitHub account

1. Open [GitHub signup](https://github.com/signup). Enter your email, password and username; verify your email.
2. Configure two-factor authentication and store recovery codes securely.
3. Visit [ajbergh/spike2-vpx](https://github.com/ajbergh/spike2-vpx). Star to bookmark; Watch to receive notifications if desired.
4. Browse [issues](https://github.com/ajbergh/spike2-vpx/issues) and [pull requests](https://github.com/ajbergh/spike2-vpx/pulls) before choosing work. Discuss substantial architectural changes first.

## 3. Install the Windows development tools

Use Windows 10 or 11 x64. Prefer a development PC or test VM over your working cabinet; you can transfer a local installer later.

| Tool | Purpose and download |
|---|---|
| VS Code | Editor: [download](https://code.visualstudio.com/download) |
| Git for Windows | Git CLI and Credential Manager: [download](https://git-scm.com/download/win) |
| GitHub CLI (optional, recommended) | gh authentication, issues, PRs: [download](https://cli.github.com/) |
| Python 3.13 x64 | Match CI; full distribution with pip and Tcl/Tk: [download](https://www.python.org/downloads/windows/) |
| CMake | Native LCD plugin compilation: [download](https://cmake.org/download/) |
| Visual Studio Build Tools | MSVC and Windows SDK: [download](https://visualstudio.microsoft.com/downloads/) |
| LLVM Clang with LLD (for local native engine builds) | Cross-compiles the ARM guest shim: [download](https://releases.llvm.org/) |
| Inno Setup 6.3+ (6.x) | Windows installer packaging: [download](https://jrsoftware.org/isdl.php) |

During VS Code and Git installation, enable command-line access/PATH. Install full Python (not the embeddable package), with pip, Tcl/Tk and PATH enabled. In Visual Studio Build Tools select **Desktop development with C++** including MSVC x64/x86, Windows SDK and C++ CMake tools. The full Visual Studio IDE is unnecessary. Install Inno Setup from the 6.x series; the build searches for Inno Setup 6.

Alternatively, use Windows Package Manager from PowerShell for the core tools:

```powershell
winget install --id Microsoft.VisualStudioCode -e
winget install --id Git.Git -e
winget install --id GitHub.cli -e
winget install --id Python.Python.3.13 -e
winget install --id Kitware.CMake -e
```

Install Build Tools and Inno Setup 6 separately as above. Restart the terminal and check:

```powershell
git --version
gh --version
python --version
cmake --version
code --version
python -c "import platform, tkinter; print(platform.machine()); print(tkinter.TkVersion)"
```

Expect Python 3.13.x, AMD64 and a Tk version. If python resolves to another version, use py -3.13 or correct PATH. If a command is missing, restart the terminal and check installation/PATH. The gh and code CLI are optional if you use the browser and VS Code UI.

## 4. Configure Git and authenticate

Use your own identity or GitHub's private noreply email from [email settings](https://github.com/settings/emails).

```powershell
git config --global user.name "Your Name"
git config --global user.email "your@email.com"
git config --global init.defaultBranch main
gh auth login
```

Choose GitHub.com, HTTPS, browser login, and authenticate Git if asked. Complete the browser authorization; never share tokens or passwords.

```powershell
gh auth setup-git
gh auth status
```

Without gh, Git Credential Manager (installed with Git for Windows) can open a browser on your first authenticated push. See [GitHub CLI authentication](https://cli.github.com/manual/gh_auth_login).

## 5. Fork and clone the project

In the [official repository](https://github.com/ajbergh/spike2-vpx), select **Fork**, choose your account, keep the name spike2-vpx and copy main for ordinary contributions. Create the fork. Your fork lives at github.com/YOUR-USERNAME/spike2-vpx.

Open PowerShell and use a user-writable development folder; replace YOUR-USERNAME in all examples.

```powershell
New-Item -ItemType Directory -Force "$HOME\Development"
Set-Location "$HOME\Development"
git clone https://github.com/YOUR-USERNAME/spike2-vpx.git
Set-Location spike2-vpx
git remote add upstream https://github.com/ajbergh/spike2-vpx.git
git remote -v
```

Origin must point to your fork; upstream to ajbergh/spike2-vpx. Both may show fetch and push URLs; push normal work to origin only. If upstream already exists, inspect it rather than adding it again.

**Alternative:** if you have not already forked and cloned, run gh repo fork ajbergh/spike2-vpx --clone from your development folder, then enter spike2-vpx and verify both remotes. Or open VS Code, Ctrl+Shift+P, Git: Clone, paste your fork URL, choose a folder and add upstream in the integrated terminal. Do not download a ZIP; it lacks Git history. The repository is large; reserve several GB of free disk space plus space for build artifacts.

[Official fork instructions](https://docs.github.com/en/pull-requests/how-tos/work-with-forks/fork-a-repo).

## 6. Open VS Code and explore the project

From the repository root:

```powershell
code .
```

Or File > Open Folder. Review the workspace before trusting it. Use Terminal > New Terminal with PowerShell.

![Illustrative VS Code workspace layout, not a screenshot](assets/contributing/editor.svg)

| Panel | Shortcut |
|---|---|
| Explorer | Ctrl+Shift+E |
| Search | Ctrl+Shift+F |
| Source Control | Ctrl+Shift+G |
| Extensions | Ctrl+Shift+X |
| Terminal | Ctrl+backtick |
| Command Palette | Ctrl+Shift+P |

Install official extensions: Python, Pylance, PowerShell, C/C++, CMake Tools (Microsoft), GitHub Pull Requests (GitHub), and optionally GitLens (GitKraken).

### Repository map

| Path | Purpose |
|---|---|
| Spike2Vpx.pyw | Windows GUI |
| spike2_vpx/ | Python application modules |
| spike2_vpx_setup.py / spike2_vpx_uninstall.py | Setup and removal |
| Play-Spike2Vpx.ps1 | PowerShell launcher |
| tools/ | Runtime and emulation integration |
| plugins/ | Native Windows LCD plugin (`spike2lcd/`) and Linux VPX plugin (`spike2/`) |
| installer/ | Installer configuration and native build |
| scripts/ | Build automation |
| assets/ | Graphics and artwork |
| Docs/ | Guides and release notes |
| tests/ | Automated tests |
| .github/workflows/ | GitHub Actions |
| requirements-windows.txt / requirements-dev.txt | Dependencies |
| VERSION | Release version |
| README.md / LEGAL.md / LICENSE | Overview and legal requirements |

Read [Development.md](Docs/Development.md), [User-Guide.md](Docs/User-Guide.md), [Supported-Tables.md](Docs/Supported-Tables.md) and [LEGAL.md](LEGAL.md). Start UI changes in Spike2Vpx.pyw; functionality in spike2_vpx/; native LCD in plugins/spike2lcd/; setup and installer changes in installer/ and setup scripts; regression tests in tests/.

## 7. Set up Python and run from source

From the root of the cloned repository:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-windows.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

If py is not available, use python -m venv .venv after verifying Python 3.13 x64. In VS Code, Ctrl+Shift+P > Python: Select Interpreter > .venv\Scripts\python.exe. Optionally activate with .\.venv\Scripts\Activate.ps1; direct execution works even when activation is blocked.

```powershell
.\.venv\Scripts\python.exe Spike2Vpx.pyw
```

Run directly from source for quick UI and application tests; no installer is required for every Python edit. Source execution still needs the Windows-native runtime (see [Development.md](Docs/Development.md)) and compatible VPX (10.8 x64 or 10.9 BGFX x64) for gameplay. Follow the user guide; use your own lawful game images and tables. Do not use an experimental build on a production cabinet without backups.

## 8. Create a development branch

Check git status first; commit or otherwise safely preserve existing work before switching.

```powershell
git switch main
git fetch upstream
git merge --ff-only upstream/main
git push origin main
git switch -c feature/my-first-improvement
git branch --show-current
```

If fast-forward fails, stop and inspect divergence instead of forcing. Do not develop on main. Use one focused branch for each task. Example names: feature/cabinet-display-settings, fix/lcd-window-focus, docs/improve-setup-guide, perf/audio-latency, refactor/game-launcher, research/native-windows-runtime and test/vpx-launch-regression.

## 9. Develop with AI in VS Code

You can use one tool or none. Availability, pricing, UI and usage limits depend on your account and current version. Install only official publishers. Review the code and terminal commands before approval; keep agent permissions workspace-scoped. Do not expose secrets, personal logs, firmware or game assets to AI services.

### GitHub Copilot

Open Extensions (Ctrl+Shift+X), install/enable the official GitHub Copilot capabilities if needed, sign in to GitHub, select an available plan and open Chat or Agents. Ask for an explanation or plan first; then approve edits, tests and review. [Official setup guide](https://code.visualstudio.com/docs/setup/copilot/).

### OpenAI Codex

In Extensions search for Codex, install the official OpenAI extension, open the Codex panel and authenticate with a supported ChatGPT or API account. Open the local repository; select a local workspace session and grant only necessary permissions. Codex can plan, edit multiple files, run commands and review diffs. [Official Codex IDE guide](https://developers.openai.com/codex/ide/).

### Claude Code

Install the official Claude Code VS Code extension from Anthropic. Open the panel (or Command Palette > Claude Code), authenticate with an eligible account, and work in the local repository. Git for Windows is recommended on native Windows. [Official Claude Code VS Code guide](https://code.claude.com/docs/en/vs-code).

All three can explain code, propose fixes, edit files, run tests and assist with Git. No agent guarantees correctness; you own every line submitted.

### Copyable prompts

**Onboarding:**

> Review README.md, Docs/Development.md, relevant code, tests and build scripts. Explain the architecture and local build/test workflow. Identify my branch and uncommitted changes. Do not edit anything yet.

**Bug fix:**

> Investigate [problem]. Expected: [behavior]. Actual: [behavior]. Environment: [Windows, VPX, cabinet]. Find the root cause and propose the smallest fix before editing. After approval, implement and add regression tests. Preserve existing behavior; do not commit or push without approval.

**Feature:**

> Implement [specific feature and acceptance criteria]. Review existing architecture, propose a plan, preserve compatibility with desktop/cabinet/VR where relevant, follow conventions, add tests, update docs, run tests and installer build when appropriate, and report changed files, results and limitations. Do not change VERSION, tag, commit, push or publish without approval.

**Test failure:**

> Investigate this error: [sanitized output]. Distinguish a regression from an environment problem. Fix the cause without disabling tests or weakening assertions. Rerun relevant tests and report actual results.

**Pre-PR review:**

> Review my branch against upstream/main including uncommitted changes. Check correctness, security, compatibility, performance, error handling, maintainability and missing tests. Report severity and file locations. Do not edit until approved.

## 10. Build the Windows installer locally

The source checkout includes a supported build entry point. Requirements: full Python 3.13 x64 with Tcl/Tk, CMake, MSVC and Windows SDK, Inno Setup 6.3+ (6.x), internet access for SDK headers and Python dependencies.

![Installer build pipeline](assets/contributing/build.svg)

From the repository root in PowerShell:

```powershell
.\scripts\build-windows-installer.ps1 -Python ".\.venv\Scripts\python.exe"
```

Or use .\scripts\build-windows-installer.ps1 if the default python.exe is the correct full x64 installation. The wrapper invokes installer/build_spike2_vpx.ps1, reads VERSION, locates ISCC.exe, checks Python, downloads and verifies pinned VPX SDK headers, builds the native LCD plugin with CMake/MSVC, stages standalone Python and dependencies, validates imports and compiles the installer.

```powershell
explorer .\installer\Output
```

Output: **installer\Output\SPIKE2-VPX-Setup.exe**. Copy it to a test system. It bundles Python and the native plugin; gameplay still requires first-run setup, runtime and VPX.

To specify the beta version explicitly without editing VERSION, run

```powershell
.\scripts\build-windows-installer.ps1 -Python ".\.venv\Scripts\python.exe" -AppVersion 0.9.0-beta2
```

Valid versions: MAJOR.MINOR.PATCH, MAJOR.MINOR.PATCH-beta, or MAJOR.MINOR.PATCH-betaN (for example, 0.9.0-beta2). Do not change VERSION or create release tags without maintainer agreement. Local output is unsigned; only run trusted builds. Do not disable security features. Back up configuration, saves and game data (and any legacy WSL setup if migrating from 0.7.x). Separate install directories alone do not isolate shared state.

### Build troubleshooting

| Symptom | Action |
|---|---|
| Python missing/wrong architecture | Full x64 Python 3.13 with Tcl/Tk; check PATH or -Python. |
| CMake missing | Install CMake, reopen VS Code. |
| C++ compiler missing | Install Desktop development with C++ and Windows SDK. |
| ISCC.exe not found | Install Inno Setup 6 or supply its compiler path. |
| SDK download/hash error | Check network and pinned source; never bypass verification. |
| pip dependency failure | Check Python version, network and error output. |
| Script blocked | Inspect script and execution policy; use a process-scoped policy only if appropriate. |

```powershell
.\scripts\build-windows-installer.ps1 -InnoSetupPath "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

For a trusted script, Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned applies only to the current PowerShell process when allowed by organizational policy. Do not permanently weaken execution policy.

References: [build wrapper](scripts/build-windows-installer.ps1), [installer implementation](installer/build_spike2_vpx.ps1), [development docs](Docs/Development.md).

## 11. Test and review before committing

Run the existing tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

To reproduce the Windows CI SDK setup:

```powershell
$env:VPX_PLUGIN_SDK = .\installer\vpx_plugin_sdk.ps1 -Path (Join-Path $env:TEMP "spike2-vpx-plugin-sdk") -Download
.\.venv\Scripts\python.exe -m pytest -q
```

Use -v for verbose output. Report counts, skips and failures. The Linux CI job separately exercises runtime imports, audio, shell syntax and LCD renderer compilation; see [.github/workflows/test.yml](.github/workflows/test.yml). Windows tests do not replace it.

### Manual validation checklist

Check only items actually tested; mark unrelated items N/A and list limitations.

- [ ] Launch application, save settings, import image, pair table, play and exit.
- [ ] Verify LCD, audio, focus, cleanup and existing game pairings.
- [ ] Test single-screen/multimonitor, VPX 10.8/10.9, VR or DOF if affected.
- [ ] Test installer, upgrade and preservation of existing settings if affected.
- [ ] Check logs for new errors; note exact versions and hardware.

Use a test PC or VM when possible. For UI changes provide before/after screenshots or video. Redact personal information. Review Source Control (Ctrl+Shift+G), open each changed file's diff, and run:

```powershell
git status
git diff --stat
git diff
git diff --check
```

Check new/untracked files too. Do not include unrelated changes. Review AI-generated code yourself.

## 12. Commit and push to your fork

Stage only intended files, for example:

```powershell
git add Docs/Development.md
git diff --cached
git diff --cached --check
git commit -m "docs: improve developer setup instructions"
git push -u origin HEAD
```

Use git add . only after inspecting all changes. Typical commit prefixes: feat, fix, docs, test, refactor, perf, build, ci. Write a specific description. In VS Code you can stage using the + icon, enter a message and Commit; use Publish Branch or Push to upload. Subsequent pushes on the same branch use git push.

## 13. Submit your pull request

![Correct pull request direction: your fork and feature branch into official main](assets/contributing/pr.svg)

**GitHub website:** Visit your fork; select Compare & pull request. If absent, use the official repository's Pull requests > New pull request > compare across forks. Verify base repository ajbergh/spike2-vpx, base main, head repository YOUR-USERNAME/spike2-vpx and compare feature/my-first-improvement. Add title and body; select Create pull request. For early feedback choose draft.

**GitHub CLI:**

```powershell
gh pr create --repo ajbergh/spike2-vpx --base main --head YOUR-USERNAME:feature/my-first-improvement
```

Add --draft for a draft. **VS Code:** install GitHub Pull Requests and use its Create Pull Request command; verify base and head. [Official PR-from-fork instructions](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request-from-a-fork).

### PR description template

```markdown
## Summary
What changed and why?

## Problem and changes
- Describe the issue, approach and main changes.

## Testing performed
- [ ] Automated tests passed
- [ ] Installer built and tested (if applicable)
- [ ] Source/manual tests completed
- [ ] Documentation updated (if applicable)

## Test environment
Windows, VPX, SPIKE 2 VPX version/commit, desktop/PinCab/VR,
monitor, audio, DOF and relevant hardware:

## Screenshots or video

## Known limitations / untested configurations

## Related issues
Fixes #42 (only if actually resolving issue 42)

## AI assistance
Describe significant AI assistance, if applicable.
```

## 14. CI, reviews and keeping your fork current

| Workflow | Trigger and purpose |
|---|---|
| SPIKE 2 VPX tests / test | Push and PR: Windows Python tests + pinned SDK. |
| SPIKE 2 VPX tests / Linux runtime | Push and PR: Linux runtime tests, ARM guest compile check and LCD renderer. |
| Windows installer / build & Linux build | PR, manual dispatch or v* tag: Windows installer (with native engine and smoke tests) and Linux release archive (`draft-release` runs on `v*` tags). |

Check both workflow suites on a PR before merging. First-time external contributors may need maintainer approval before workflows run. On the PR, open failed Checks > Details, inspect logs and fix the root cause; do not disable tests. [Actions](https://github.com/ajbergh/spike2-vpx/actions).

```powershell
gh pr checks PR-NUMBER --repo ajbergh/spike2-vpx
gh pr checks PR-NUMBER --repo ajbergh/spike2-vpx --watch
```

Replace PR-NUMBER with the actual number. Respond to review on the existing feature branch; commit and git push again. The same PR updates automatically. Maintainers decide whether to merge.

Before starting another contribution:

```powershell
git switch main
git fetch upstream
git merge --ff-only upstream/main
git push origin main
git switch -c feature/my-next-improvement
```

Alternatively sync the fork on GitHub or with gh repo sync YOUR-USERNAME/spike2-vpx --source ajbergh/spike2-vpx --branch main, then update the local main. To refresh an existing feature branch:

```powershell
git switch feature/my-first-improvement
git fetch upstream
git merge upstream/main
```

If conflicts arise, inspect affected files, resolve deliberately, stage and commit; rerun tests and push. If uncertain, git merge --abort returns to the pre-merge state for an in-progress merge. Do not force-push shared branches.

## 15. Community standards and your first contribution

Good contributions include reproducible bug fixes, documentation, better error messages, accessibility and usability, cabinet compatibility, performance and regression tests. Discuss major architecture, dependencies, platform support, installer or runtime security changes before implementation. See [issues](https://github.com/ajbergh/spike2-vpx/issues).

Never commit proprietary firmware, card images, ROMs, extracted media, unlicensed artwork or tables, private credentials, sensitive logs, generated installers, local environments or unnecessary agent settings. Read [LEGAL.md](LEGAL.md) and [LICENSE](LICENSE). The existing .gitignore excludes Python caches, .venv, installer/build and installer/Output; it is not a substitute for reviewing git status.

A good first task is to fix a confusing tooltip or a documentation typo. Find the issue, create a branch, ask AI to locate the relevant code if needed, change only that part, run appropriate tests, review the diff, commit, push and open a PR. Do not feel obliged to use AI or to implement a major feature.

### Daily workflow / quick reference

```powershell
# Start with clean main and create a branch
git switch main
git fetch upstream
git merge --ff-only upstream/main
git push origin main
git switch -c feature/my-new-feature
code .
# After editing:
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe Spike2Vpx.pyw
# Close the application before building
.\scripts\build-windows-installer.ps1 -Python ".\.venv\Scripts\python.exe"
git status
git diff
git diff --check
# Stage only files you intend to submit
git add PATH-TO-CHANGED-FILE
git diff --cached
git commit -m "feat: describe the improvement"
git push -u origin HEAD
gh pr create --repo ajbergh/spike2-vpx --base main --head YOUR-USERNAME:feature/my-new-feature
```

Other useful commands: git branch, git branch --show-current, git remote -v, git log --oneline -10, git diff --cached, gh auth status, gh pr view PR-NUMBER --repo ajbergh/spike2-vpx --web.

### Final readiness checklist

- [ ] Dedicated branch based on the appropriate upstream branch.
- [ ] Focused changes; AI output and all files personally reviewed.
- [ ] Relevant tests, build and manual validation completed or limitations disclosed.
- [ ] Documentation updated as needed.
- [ ] No unauthorized content, secrets or generated artifacts.
- [ ] Meaningful commit and PR description; correct base repository and branch.
- [ ] Ready to respond to feedback and CI results.

**Start small, test carefully and share your knowledge. Every meaningful contribution helps the virtual pinball community.**

[Project repository](https://github.com/ajbergh/spike2-vpx) · [Issues](https://github.com/ajbergh/spike2-vpx/issues) · [Pull requests](https://github.com/ajbergh/spike2-vpx/pulls)
