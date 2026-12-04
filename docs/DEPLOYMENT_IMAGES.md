# Deployment Images — One Story

Step 12 Phase 1. Every image is built from a clean checkout in CI
(`.github/workflows/ci-step11.yml`, job `worker_images_build_and_import`) and
must import its libraries inside the image before it is accepted.

## Images

| Image | Dockerfile | Installs | Serves |
|---|---|---|---|
| **API / web** | `Dockerfile` (Render) and `docker/Dockerfile.api` | `requirements/core-pydantic2.txt` (hash-locked) | HTTP API + web app |
| **Agent worker** | `docker/Dockerfile.agent-worker` | `core-pydantic2`, `agents`, `durable`, `connectors` (hash-locked) | CommandBus, scheduler, evolution, connectors |
| **Browser worker** | `docker/Dockerfile.browser-worker` | `browser` (Playwright + Chromium) | Browser capability under the policy engine |

The API image was moved from `requirements.txt` (Pydantic 1.10.27) to the
hash-locked `core-pydantic2.txt` group as part of the Pydantic 2 fix request
(`fix-023`). The code already supports both Pydantic majors at the typed-output
boundary (`core/llm/typed_output.py`: `model_validate` when present, else
`parse_obj`).

> **Verification status:** the image build and in-image import smoke tests run in
> CI on GitHub-hosted runners. They could not be executed on the Termux build
> host (no Docker), so local status is `UNVERIFIED_ON_REAL_HOST`; CI is the
> source of truth. Do not claim a clean image build until the CI job is green.

## Running the workers on the free Render plan

Render's free plan runs the web service only. The API reports each worker in
`/readyz` under `checks.workers`:

- `NOT_CONFIGURED` — no worker URL and no embedded worker (honest default).
- `EMBEDDED` — `ZONATA_EMBEDDED_WORKER=1` runs the CommandBus worker in-process.
- `REACHABLE` / `UNREACHABLE` — a configured `ZONATA_AGENT_WORKER_URL` /
  `ZONATA_BROWSER_WORKER_URL` was probed at `/healthz`.

A configured-but-unreachable worker makes `/readyz` return `503`; a missing
worker is reported as `NOT_CONFIGURED` and never as healthy.

### Zero-cost options (owner chooses; none is selected here)

1. **Embedded worker** — set `ZONATA_EMBEDDED_WORKER=1` on the single web
   service. Simplest; the worker competes with the API for the free instance's
   CPU/RAM.
2. **Second free service / self-hosted compose** — run the agent worker as a
   second free Render service (or a `docker compose` host the owner controls)
   and point `ZONATA_AGENT_WORKER_URL` at it. Browser worker needs a host with
   Chromium and is usually not free.

### Paid option (cost to be quoted by the owner)

A paid Render instance (or equivalent) removes the single-instance CPU/RAM
ceiling and keeps the API and workers isolated. **No paid plan is selected or
assumed here.** The owner must approve any paid service before it is enabled.

## Rollback

The deploy-branch change is a one-line edit to `render.yaml`. To roll back:

```bash
git revert <render-yaml-commit>
```

That restores `branch: ui-redesign`; the deploy-drift gate then fails again by
design (fail-closed), so the rollback is visible rather than silent.

## CI commands

```bash
# Deploy-drift gate (passes on main, fails on a stale branch)
python3 scripts/check_deploy_drift.py --release-branch main

# Image builds + in-image imports (CI only)
docker build -t zonata/api -f docker/Dockerfile.api .
docker run --rm --entrypoint python3 zonata/api -c "import pydantic, core.departments.schema; print(pydantic.__version__)"
```
