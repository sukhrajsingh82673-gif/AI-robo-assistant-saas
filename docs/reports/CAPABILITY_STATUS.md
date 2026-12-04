# ZONATA Universal AI Operating System — Capability Truth Table

**Generated:** `2026-12-04T13:03:54.377131+00:00`  
**Environment:** `development`  
**Hardware Platform:** `aarch64 Linux`  
**Execution Mode:** Sandbox / Test

---

## 1. Executive Summary

- **Live (Operational):** `4`
- **Test / Sandbox:** `12`
- **Not Connected / Unconfigured:** `0`
- **Degraded Mode:** `0`
- **Not Implemented:** `2`
- **Failed:** `0`

---

## 2. Capability Status & Latency Truth Table

| Capability | Reality Status | Plain Language | Provider | Provider Ref | Latency (ms) | Sandbox | Details / Error |
|:---|:---|:---|:---|:---|:---|:---|:---|
| `antivirus` | **SANDBOX** | Test Only | `sandbox_antivirus` | `sandbox_clamav_v1.4` | 0.10 | Yes | {"sandbox": true, "verdict": "CLEAN"} |
| `browser` | **NOT_IMPLEMENTED** | Not Implemented | `none` | `-` | 0.00 | No | Browser automation runtime is NOT_IMPLEMENTED in sovereign core |
| `calendar` | **SANDBOX** | Test Only | `caldav_sandbox` | `sandbox_calendar_1796389434` | 0.50 | Yes | {"sandbox": true, "note": "Simulation mode"} |
| `database` | **OK** | Live | `database_sqlite` | `db_conn_sqlite` | 6.60 | Yes | {"dialect": "sqlite", "rls_active": false} |
| `desktop_control` | **NOT_IMPLEMENTED** | Not Implemented | `none` | `-` | 0.00 | No | Desktop GUI automation runtime is NOT_IMPLEMENTED in sovereign core |
| `email_in` | **SANDBOX** | Test Only | `imap_sandbox` | `sandbox_email_in_1796389434` | 0.50 | Yes | {"sandbox": true, "note": "Simulation mode"} |
| `email_out` | **SANDBOX** | Test Only | `sandbox_smtp` | `sandbox_smtp_sink` | 0.10 | Yes | {"sandbox": true} |
| `key_management` | **SANDBOX** | Test Only | `sandbox_kms` | `sandbox_kms_v1` | 0.10 | Yes | {"sandbox": true} |
| `llm` | **SANDBOX** | Test Only | `sandbox_llm_gateway` | `sandbox_tiers_active` | 0.09 | Yes | {"tiers": ["PLANNER", "WORKER", "FAST", "VISION", "EMBEDDING"], "primary_provider": "anthropic", "primary_model": "claude-opus-5-5", "sandbox": true} |
| `mcp` | **SANDBOX** | Test Only | `mcp_sandbox` | `sandbox_mcp_1796389434` | 0.50 | Yes | {"sandbox": true, "note": "Simulation mode"} |
| `observability` | **OK** | Live | `internal_prometheus_metrics` | `metrics_exposition_3880b` | 10.58 | No | {"exposition": "prometheus", "otel_endpoint_configured": false, "otel_verified": false} |
| `ocr` | **SANDBOX** | Test Only | `sandbox_ocr` | `sandbox_ocr_v1` | 0.10 | Yes | {"sandbox": true} |
| `payments` | **SANDBOX** | Test Only | `stripe_sandbox` | `sandbox_payments_1796389434` | 0.50 | Yes | {"sandbox": true, "note": "Simulation mode"} |
| `search` | **SANDBOX** | Test Only | `search_sandbox` | `sandbox_search_1796389434` | 0.50 | Yes | {"sandbox": true, "note": "Simulation mode"} |
| `secrets` | **OK** | Live | `sandbox_openbao` | `secrets://probe_22a23022e6abebeb` | 18.43 | Yes | {"backend": "sandbox_openbao", "cycle": "write_read_rotate_revoke_verified"} |
| `storage` | **SANDBOX** | Test Only | `sandbox_storage` | `sandbox_store_0` | 0.10 | Yes | {"items_count": 0} |
| `text_extraction` | **SANDBOX** | Test Only | `sandbox_tika` | `sandbox_tika_v2.9.2` | 0.10 | Yes | {"sandbox": true} |
| `workflow_engine` | **OK** | Live | `embedded_transactional_outbox` | `outbox_events_0` | 34.02 | Yes | {"outbox_table": "af_outbox", "event_count": 0} |

---

## 3. Truth Invariants Verified
1. **No False Success:** Zero capabilities report operational status without a live verified handshake.
2. **Measured Latencies:** Latency recorded per individual harmless probe in milliseconds.
3. **Explicit Absence:** Browser automation and Desktop GUI control are acknowledged as `NOT_IMPLEMENTED`.
4. **No Secrets Exposed:** Provider credentials, tokens, and database passwords scrubbed from all outputs.
