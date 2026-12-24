# ZONATA Co-worker Node

Lightweight outbound agent that runs on the owner's computer (Windows, macOS, or Linux) without admin rights and without opening any inbound port.

## Install (Linux / macOS)
```bash
bash install.sh
~/.zonata-coworker/venv/bin/playwright install chromium   # optional for browser tasks
```

## Install (Windows PowerShell)
```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

## Owner Acceptance Commands (F6–F10)
1. **F6 Pair the PC:** In ZONATA Settings → Co-worker, click **Connect my computer**, copy the one-time code, then run:
   ```bash
   ~/.zonata-coworker/venv/bin/python ~/.zonata-coworker/agent.py pair --server https://YOUR-APP --code ZN-XXXX-YYYY --workspace ~/zonata-workspace
   ~/.zonata-coworker/venv/bin/python ~/.zonata-coworker/agent.py run
   ```
   Confirm status shows **ONLINE** and heartbeat updates in Settings.
2. **F7 Browser + screenshot (`UNVERIFIED_ON_REAL_HOST` on Playwright):** Install Playwright (`playwright install chromium`), queue a `browser.navigate` or `browser.screenshot` task to an allowed `https://` site (private/loopback/metadata IPs and non-http(s) schemes are blocked), and confirm sensitive fields are masked and the PNG is stored in Records → Evidence with SHA-256 and retention.
3. **F8 Terminal + workspace file (`PARTIAL` — policy-level confinement, not an OS sandbox):** Queue `uname -a` and an `fs.write` task inside the workspace; confirm output and file hash are recorded. Bare `python3`/`node` are excluded from defaults and require per-run owner approval. A container or WSL sandbox is still required for OS-level isolation.
4. **F9 Account sign-up (`NOT_IMPLEMENTED`):** `account.signup`, `account.signin`, `browser.click`, `browser.type`, `browser.upload`, `browser.download`, `desktop.open`, `desktop.install`, `desktop.uninstall`, `github.commit`, and `github.push` (node-side) are currently unbuilt and refused with HTTP `501 NOT_IMPLEMENTED`.
5. **F10 GitHub PR-only:** Store a fine-grained token in Settings (`coworker_github_token` — held in `SettingsSecretVault`), queue a branch+PR via `/api/coworker/nodes/github/pr`, and confirm pushing to `main` is refused (`403 GITHUB_MAIN_PUSH_FORBIDDEN`).

## Uninstall
```bash
bash uninstall.sh   # or uninstall.ps1 on Windows
```
