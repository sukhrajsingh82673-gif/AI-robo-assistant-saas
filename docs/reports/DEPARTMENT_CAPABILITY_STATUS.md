# ZONATA Department Capability Status Register

**Generated From Repository Code, Process Packs & Benchmark Suites (Step 10A)**  
**Domains Covered:** 10 | **Benchmark Suite Definitions:** 250 | **Production `DepartmentBasePort` Implementations:** 0 | **Benchmarks in Main CI (`ci.yml`):** No

> [!NOTE]
> Every department's deterministic business calculators and policy checks execute in-process and pass unit/scenario suites, while external SaaS adapters (`TwentyCrmAdapter`, `HubSpotCrmAdapter`, `ChatwootAdapter`, `ZammadAdapter`, `BaseAdPlatformAdapter`, `SovereignLogisticsAdapter`, `CubeSemanticAdapter`) and workflow re-read stores (`db_records`) remain in-memory/sandbox stubs (`PARTIAL`) until wired to live services and persisted schemas.

## Department Reality Matrix

| Code | Department | Core Modules | Adapter / Transport Symbols | Workflow Pack | Effective Status | Findings / Clearing Requirement |
|:---|:---|:---|:---|:---|:---|:---|
| `FIN` | Finance & Accounting | 5 | `IndiaGSTEngine` | `packs/record_to_report/v1/pack.yaml` | **PARTIAL** | In-process/sandbox only (in_memory_workflow_state); Wire live NIC/IRP GST e-invoicing portal credentials and bank feed integration. |
| `SALES` | Sales & CRM | 5 | `NativeCrmAdapter`, `TwentyCrmAdapter`, `HubSpotCrmAdapter` | `packs/lead_to_cash/v1/pack.yaml` | **PARTIAL** | In-process/sandbox only (native_fallback, mock_leased_token, in_memory_workflow_state); Replace native_fallback / mock_leased_hubspot_token in TwentyCrmAdapter & HubSpotCrmAdapter with real HTTP clients. |
| `SUPPORT` | Customer Support | 4 | `NativeHelpdeskAdapter`, `ChatwootAdapter`, `ZammadAdapter` | `packs/support_to_resolution/v1/pack.yaml` | **PARTIAL** | In-process/sandbox only (native_fallback, in_memory_workflow_state); Wire live HTTP transport in ChatwootAdapter and ZammadAdapter instead of native_fallback. |
| `MKT` | Marketing & Brand | 5 | `BaseAdPlatformAdapter`, `GoogleAdsAdapter`, `MetaAdsAdapter`, `LinkedInAdsAdapter` | `none` | **PARTIAL** | In-process/sandbox only (mock_leased_token); Replace static in-memory metrics and mock_leased_*_token in BaseAdPlatformAdapter with live ad API integrations. |
| `HR` | HR & Workforce | 5 | `none` | `packs/hire_to_retire/v1/pack.yaml` | **PARTIAL** | In-process/sandbox only (in_memory_workflow_state); Bind DepartmentBasePort health check and external payroll disbursement rail when vendor credentials are provisioned. |
| `OPS` | Operations & Production | 5 | `none` | `packs/plan_to_deliver/v1/pack.yaml` | **PARTIAL** | In-process/sandbox only (in_memory_workflow_state); Implement concrete DepartmentBasePort health/metric reporter and persist workflow re-read state in SQL. |
| `SCM` | Supply Chain & Procurement | 5 | `SovereignLogisticsAdapter` | `packs/procure_to_pay/v1/pack.yaml` | **PARTIAL** | In-process/sandbox only (in_memory_workflow_state); Wire live carrier API adapters (DHL/FedEx/UPS) behind LogisticsPort instead of in-memory SovereignLogisticsAdapter. |
| `RND` | R&D & Prototyping | 3 | `SandboxedPrototypeRunner` | `none` | **PARTIAL** | In-process/sandbox only (mock_env_vars); Wire SandboxedPrototypeRunner to real ephemeral isolated execution container rather than mock_env_vars. |
| `LEGAL` | Legal, Compliance, IT & Security | 7 | `none` | `packs/compliance_and_risk/v1/pack.yaml` | **PARTIAL** | In-process/sandbox only (in_memory_workflow_state); Replace SQLite/in-memory compliance workflow store with PG16 persistence and obtain external legal review. |
| `BI` | Analytics & BI | 5 | `CubeSemanticAdapter`, `SupersetDashboardManager` | `none` | **SANDBOX** | Deterministic core logic without live external credentials; Connect CubeSemanticAdapter & SupersetDashboardManager to live Cube/Superset endpoints over BiPort. |

## Cross-Cutting Platform Gaps

| Component | File | Current Status | Gap Summary |
|:---|:---|:---|:---|
| `DepartmentRepository` | `core/departments/models.py` | **PARTIAL** | Stores entities/budgets/events in in-memory Python dicts rather than PostgreSQL 16 tables. |
| `DepartmentBasePort` adoption | `core/departments/base_port.py` | **PARTIAL** | Concrete adapters in `core/*/` do not implement `DepartmentBasePort` (found 0 non-test adopters). |
| `ci-departments.yml` branch CI | `.github/workflows/ci-departments.yml` | **UNVERIFIED** | Standalone Step 7 CI workflow historically failed on `step7-departments`; main `ci.yml` covers `tests/test_step7_*.py` but omits `test_department_benchmarks.py`. |
