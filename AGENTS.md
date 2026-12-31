# SPIKE 2 VPX agent and contributor instructions

- Read README.md, Docs/Development.md, Docs/User-Guide.md, LEGAL.md and relevant tests. Identify the current branch and existing changes before editing; preserve unrelated work.
- Keep one focused change per branch. Discuss large architectural changes, dependencies, runtime changes and install/uninstall behavior before implementation.
- Do not commit, push, merge, tag, publish, change VERSION, or run destructive commands without explicit approval. Never force-push main or shared branches.
- Spike2Vpx.pyw is the Windows GUI; spike2_vpx/ contains application modules; spike2_vpx_setup.py and spike2_vpx_uninstall.py handle setup/removal; Play-Spike2Vpx.ps1 handles runtime integration; tools/vpmu/ builds the VPMU ROM builder and catalogs; installer/ and scripts/ handle packaging.
- This source is VPMU-only: games run through the VPMU plugin on Windows x64 VPX 10.9 BGFX (build 7092+), without WSL. Treat WSL as legacy 0.7.x upgrade context. Consider desktop, cabinet, multimonitor, VR, audio, LCD and DOF paths when affected. Preserve user settings and read-only source card handling; do not weaken hash checks or uninstall safeguards.
- Use full x64 Python 3.13 with Tcl/Tk, matching CI. Install requirements-windows.txt and requirements-dev.txt in an isolated virtual environment. Run python -m pytest -q.
- For installer changes run scripts/build-windows-installer.ps1 (CMake, Visual C++, Inno Setup 6.3+ in the 6.x series). Pull requests run the Windows installer workflow and the Windows tests in .github/workflows/test.yml. Report unavailable tests and skips honestly; never weaken tests just to pass CI.
- Add regression tests and update affected documentation. Review git status, git diff, git diff --check and staged changes. Include manual test environment and limitations in the PR.
- Never submit secrets, sensitive logs, proprietary firmware, SD-card images, unlicensed tables/artwork, extracted media, generated installers or local environments. Follow LICENSE and LEGAL.md. Do not send sensitive data to AI services. Use isolated test machines and obtain explicit permission before touching cabinet setup, registry, legacy WSL installations or application state.

## Delegation
- Decide whether to delegate before you read any code.
- Broad searches (where something is handled, every caller of a function): launch a `scout`.
- A change that touches more than three files: launch a `worker` with the goal; don't read those files first.
- Independent parts: one subagent each, launched in parallel.
- A quick lookup in one file or a one-line edit: do it yourself.
- Don't redo a subagent's work to check it; read only the lines its report cites.
- You keep the decisions and write the final answer.
