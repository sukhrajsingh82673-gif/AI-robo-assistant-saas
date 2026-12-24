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
2. **F7 Browser + screenshot:** Queue a `browser.navigate` task to `https://example.com` and verify title/excerpt + screenshot SHA-256 recorded.
3. **F8 Terminal + workspace file:** Queue `uname -a` and an `fs.write` task inside the workspace; confirm output and file hash are recorded.
4. **F9 Account sign-up:** Queue `account.signup` on a test site; confirm it stops with `HUMAN_TAKEOVER` on CAPTCHA/MFA/terms.
5. **F10 GitHub PR-only:** Store a fine-grained token in Settings (`coworker_github_token`), queue a branch+PR via `/api/coworker/nodes/github/pr`, and confirm pushing to `main` is refused (`403 GITHUB_MAIN_PUSH_FORBIDDEN`).

## Uninstall
```bash
bash uninstall.sh   # or uninstall.ps1 on Windows
```
