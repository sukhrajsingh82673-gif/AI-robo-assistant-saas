# Step 11 Phase 3 — Browser Engine Evaluation (`Playwright` & `Browser Use`)

## Decision

**Playwright** (`playwright==1.65.2`, Apache-2.0, pinned in `requirements/browser.txt`) is ZONATA's primary browser automation engine behind `core/ports/browser.py` (`BrowserPort`).

**Browser Use** (MIT) is supported **behind the same `BrowserPort` / `BrowserUseExecutionProvider` boundary** inside the isolated browser worker image (`docker/Dockerfile.browser-worker`) rather than in the core API image:
1. **License & Security Posture:** Both Playwright (Apache-2.0) and Browser Use (MIT) are permissive open-source licenses with zero viral GPL/AGPL exposure.
2. **Dependency Isolation:** Core API retains Pydantic compatibility stability; browser worker image installs pinned `requirements/browser.txt` + Chromium cleanly without inflating the API container.
3. **Closed F7 Surface:** `BrowserActionType` and `BaseBrowserProvider` / `SandboxBrowserProvider` / `PlaywrightBrowserProvider` now expose `GOTO`, `CLICK`, `FILL`, `SELECT_OPTION`, `PRESS`, `SUBMIT`, `UPLOAD`, `EVALUATE`, `SCREENSHOT`, `CONTENT`, `DOWNLOAD`, `OPEN_TAB`, `SWITCH_TAB`, and `CLOSE_TAB`, with per-tenant/company `BrowserContext` isolation and `ChallengeDetector` enforcement on every navigation.
4. **Rule 25 Compliance:** Automated CAPTCHA/Turnstile/reCAPTCHA solving or proxy rotation is strictly prohibited; verification challenges immediately halt automation and hand off to `human_inbox` (`VERIFICATION_CHALLENGE`).
