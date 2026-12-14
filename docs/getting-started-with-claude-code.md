# Getting started with Claude Code

How to set up INAV-FIT on a Windows PC and continue the project with Claude Code.

## 1. Get the code and the environment

In PowerShell:

```powershell
git clone https://github.com/<your-user>/INAV-FIT.git
cd INAV-FIT
pixi run check
```

[pixi](https://pixi.sh) installs Python and the dev tools from `pixi.lock` on first run; `pixi run check` should end with all tests passing. `CLAUDE.md` at the top of the folder is read by Claude Code automatically.

To publish your own copy, create an empty public GitHub repository (no README or license, both are already here) and push, or with the GitHub CLI: `gh repo create INAV-FIT --public --source . --push`.

## 2. Start Claude Code

Install Claude Code for Windows by following Anthropic's official setup page, then start it from the repository folder:

```powershell
claude
```

Ask it something like "Summarize CLAUDE.md and tell me what Phase 0 needs" to confirm it has the context.

## 3. Suggested first tasks (Phase 0)

Each of these is a good single Claude Code session. Paste the prompt, review the plan it proposes, then let it work.

1. **Python project skeleton.** Done (decision D-010).
2. **MSP v2 framing and the MSP_SIMULATOR codec.** "Implement MSP v2 framing and an encoder/decoder for MSP_SIMULATOR sim protocol v3, matching INAV 10's `mspProcessSimulatorCommand` and `readMspSimulatorValues`. Unit-test it against hand-built byte strings."
3. **Timing spike.** "Write a script that opens the FC's COM port, sends MSP_SIMULATOR frames at 50, 75 and 100 Hz for 60 s each with X-Plane running, and reports round-trip latency, jitter and dropped replies." This decides Python versus Rust for the bridge (decision D-001).
4. **X-Plane UDP reader.** "Read aircraft truth (position, attitude, rates, airspeed, AGL) from X-Plane 12 over UDP RREF at frame rate and log it with host timestamps."
5. **Nominal baseline.** Fly the TC-001 mission with the XITL plugin as-is, record blackbox and X-Plane logs, and use them to replace the guessed envelope numbers in `docs/requirements.md`.

## 4. Keep the context current

- When you make a design decision, ask Claude Code to add it to `docs/decisions.md` and, if it changes how Claude should work, to `CLAUDE.md`.
- After applying the INAV config to a board, save `diff all` under `configs/applied/` and commit it.
- Two open items from setup: add your board's Flying Wing `mmix`/`smix` lines to `configs/inav/00-base-hitl.txt`, and tune the three `nav_fw_*_thr` values.
