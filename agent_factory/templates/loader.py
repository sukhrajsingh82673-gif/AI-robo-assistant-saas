"""ZONATA Agent Factory - Template Loader and Resolver.

Loads, validates, and instantiates Agent Templates (zonata.template/v1).
"""

import os
import re
from typing import Any, Dict, List, Optional
import yaml


class TemplateManifest:
    def __init__(self, data: Dict[str, Any], file_path: Optional[str] = None):
        self.raw = data
        self.file_path = file_path
        self.api_version = data.get("apiVersion")
        self.kind = data.get("kind")
        self.metadata = data.get("metadata", {})
        self.name = self.metadata.get("name", "")
        self.version = self.metadata.get("version", "1.0.0")
        self.category = self.metadata.get("category", "custom")
        self.default_risk_tier = self.metadata.get("default_risk_tier", "R1")
        self.parameters = data.get("parameters", {})
        self.base_spec = data.get("base_spec", {})
        self.security_requirements = data.get("security_requirements", {})
        self.test_pack = data.get("test_pack", {})

    def to_dict(self) -> Dict[str, Any]:
        return self.raw

    def instantiate(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Merge base_spec with provided parameters to create a candidate zonata.agent/v1 spec."""
        if self.parameters:
            props = self.parameters.get("properties", self.parameters) if isinstance(self.parameters, dict) else {}
            allowed = set(props.keys()) | {"name", "display_name", "version", "role_title", "mission"}
            for k in params:
                if k not in allowed:
                    raise ValueError(f"AF-PARAM-SCHEMA: Parameter '{k}' outside template schema")

        spec = {
            "apiVersion": "zonata.agent/v1",
            "kind": "Agent",
            "metadata": {
                "name": params.get("name", f"{self.name}-inst"),
                "display_name": params.get("display_name", f"{self.name.replace('-', ' ').title()}"),
                "version": params.get("version", "1.0.0"),
                "category": self.category,
                "risk_tier": self.default_risk_tier,
                "template": f"{self.name}@{self.version}"
            },
            "identity": {
                "principal_kind": "agent",
                "tenant_bound": True,
                "may_use_employees": False
            },
            "role": {
                "title": params.get("role_title", self.base_spec.get("role", {}).get("title", self.name)),
                "mission": params.get("mission", self.base_spec.get("role", {}).get("mission", "Perform assigned tasks")),
                "responsibilities": self.base_spec.get("role", {}).get("responsibilities", ["Execute domain workflows"]),
                "out_of_scope": self.base_spec.get("role", {}).get("out_of_scope", ["Direct production DB writes", "Employee command"]),
                "success_criteria": self.base_spec.get("role", {}).get("success_criteria", ["All outputs pass schema and evidence verification"]),
                "instructions": self.base_spec.get("role", {}).get("instructions", "Follow standard operational protocols.")
            },
            "model": self.base_spec.get("model", {
                "requirements": {
                    "complexity": "medium",
                    "privacy": "internal"
                }
            }),
            "capabilities": self.base_spec.get("capabilities", {"requested": []}),
            "permissions": self.base_spec.get("permissions", {
                "requested": {
                    "tools": [],
                    "network": {"external": False, "allowed_hosts": []},
                    "writes": False
                }
            }),
            "workflow": self.base_spec.get("workflow", {"type": "sequential"}),
            "memory": self.base_spec.get("memory", {
                "conversation": {"enabled": True, "max_messages": 50},
                "pii_policy": "redact"
            }),
            "limits": self.base_spec.get("limits", {
                "max_steps": 30,
                "timeout_seconds": 900,
                "max_cost_usd_per_task": 1.0
            }),
            "io": self.base_spec.get("io", {
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"}
            }),
            "observability": {
                "trace": True,
                "capture_content": "redacted"
            },
            "tests": self.base_spec.get("tests", {
                "author_cases": [
                    {"id": "smoke_01", "input": {"ping": "pong"}, "expect": {"status": "ok"}, "mandatory": True}
                ],
                "dataset_refs": [f"{self.name}-eval@1.0.0"]
            })
        }
        return spec


class TemplateLoader:
    def __init__(self, starter_dir: Optional[str] = None):
        if starter_dir is None:
            starter_dir = os.path.join(os.path.dirname(__file__), "starter")
        self.starter_dir = starter_dir
        self._templates: Dict[str, Dict[str, TemplateManifest]] = {}  # name -> {version -> Manifest}
        self.load_all()

    def load_all(self) -> None:
        if not os.path.isdir(self.starter_dir):
            return
        for fname in sorted(os.listdir(self.starter_dir)):
            if fname.endswith(".yaml") or fname.endswith(".yml"):
                fpath = os.path.join(self.starter_dir, fname)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f)
                    if isinstance(data, dict) and data.get("kind") == "AgentTemplate":
                        manifest = TemplateManifest(data, fpath)
                        name = manifest.name
                        ver = manifest.version
                        if name not in self._templates:
                            self._templates[name] = {}
                        self._templates[name][ver] = manifest
                except Exception as e:
                    # Ignore or record error
                    pass

    def list_templates(self) -> List[Dict[str, Any]]:
        results = []
        for name, versions in sorted(self._templates.items()):
            latest_ver = sorted(versions.keys(), reverse=True)[0]
            manifest = versions[latest_ver]
            results.append({
                "name": name,
                "latest_version": latest_ver,
                "versions": sorted(list(versions.keys())),
                "category": manifest.category,
                "risk_tier": manifest.default_risk_tier,
                "description": manifest.metadata.get("description", "")
            })
        return results

    def resolve(self, template_ref: str) -> Optional[TemplateManifest]:
        """Resolve 'name@semver' or 'name' (returns latest)."""
        if "@" in template_ref:
            name, ver = template_ref.split("@", 1)
            return self._templates.get(name, {}).get(ver)
        else:
            versions = self._templates.get(template_ref, {})
            if not versions:
                return None
            latest_ver = sorted(versions.keys(), reverse=True)[0]
            return versions[latest_ver]

    def register(self, manifest: TemplateManifest) -> None:
        name = manifest.name
        ver = manifest.version
        if name not in self._templates:
            self._templates[name] = {}
        self._templates[name][ver] = manifest

    def sync_to_db(
        self,
        conn: Any,
        tenant_id: Optional[str] = None,
        created_by: str = "00000000-0000-0000-0000-000000000001",
    ) -> int:
        import hashlib
        import json
        import time
        import uuid

        raw_dialect = getattr(conn, "dialect", None)
        if raw_dialect is None:
            try:
                from core.db import db as _db
                raw_dialect = getattr(_db, "dialect", None)
            except Exception:
                raw_dialect = None
        if raw_dialect is None:
            raw_dialect = "sqlite" if "sqlite" in type(conn).__module__.lower() else "postgresql"
        is_sqlite = not str(getattr(raw_dialect, "value", raw_dialect) or "sqlite").lower().startswith("postgres")
        now_val: Any = time.time() if is_sqlite else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        ph = "?" if is_sqlite else "%s"
        count = 0
        for item in self.list_templates():
            manifest = self.resolve(f"{item['name']}@{item['latest_version']}")
            if not manifest:
                continue
            tid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"zonata.template.{item['name']}"))
            vid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"zonata.template.{item['name']}@{item['latest_version']}"))
            manifest_json = json.dumps(manifest.to_dict(), sort_keys=True)
            manifest_sha = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
            compat_json = json.dumps(manifest.raw.get("compat") or {"spec_api": "^1", "capability_api": "^1"})
            conn.execute(
                f"""
                INSERT INTO af_template (
                    id, tenant_id, name, category, default_risk_tier, status, created_at
                ) VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, 'ACTIVE', {ph})
                ON CONFLICT DO NOTHING
                """,
                (tid, tenant_id, item["name"], item["category"], item["risk_tier"], now_val),
            )
            conn.execute(
                f"""
                INSERT INTO af_template_version (
                    id, tenant_id, template_id, semver, manifest, manifest_sha256,
                    compat, review_status, created_by, created_at
                ) VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'APPROVED', {ph}, {ph})
                ON CONFLICT DO NOTHING
                """,
                (
                    vid,
                    tenant_id,
                    tid,
                    item["latest_version"],
                    manifest_json,
                    manifest_sha,
                    compat_json,
                    created_by,
                    now_val,
                ),
            )
            count += 1
        if hasattr(conn, "commit"):
            conn.commit()
        return count


_AGENCY_TOOL_MAP: Dict[str, str] = {
    "web_search": "web.search",
    "web_fetch": "web.fetch_page",
    "fetch": "web.fetch_page",
    "browser": "web.fetch_page",
    "bash": "terminal.execute_safe",
    "shell": "terminal.execute_safe",
    "terminal": "terminal.execute_safe",
    "psql": "db.query_readonly",
    "sql": "db.query_readonly",
    "db_query": "db.query_readonly",
    "email": "email.send",
    "email_sender": "email.send",
    "slack": "slack.notify",
    "doc_generate": "doc.generate",
    "doc_parse": "doc.parse",
    "git_read": "git.read",
    "git_commit": "git.commit",
    "code_test": "code.test",
    "memory": "memory.retrieve",
    "knowledge": "knowledge.search",
    "calculator": "calculator",
}


def map_agency_agent_markdown(
    markdown_text: str,
    template_name: str,
    category: str = "operations",
    source_repo: str = "msitarzewski/agency-agents",
    source_license: str = "MIT",
    source_commit: str = "curated-2026",
) -> Dict[str, Any]:
    """Map an external Markdown role definition into a governed ZONATA TemplateManifest (Rule 5 & G01)."""
    from core.agent_import.license_gate import LicenseGate
    from agent_factory.spec.validator import SpecValidator, scan_for_credentials

    LicenseGate.verify_license(source_license)
    lines = [ln.strip() for ln in (markdown_text or "").splitlines() if ln.strip()]
    title = template_name.replace("-", " ").title()
    mission = "Execute governed department workflows under ZONATA policy."
    raw_tools: List[str] = []

    for ln in lines:
        if ln.startswith("# "):
            title = ln[2:].strip()[:120]
        elif ln.lower().startswith("role:") or ln.lower().startswith("mission:"):
            mission = ln.split(":", 1)[1].strip()[:1000]
        elif ln.lower().startswith("tools:"):
            raw_tools.extend([t.strip().lower() for t in ln.split(":", 1)[1].split(",") if t.strip()])

    mapped_tools: List[str] = []
    validator = SpecValidator()
    for t in raw_tools:
        cand = _AGENCY_TOOL_MAP.get(t, t)
        if cand in validator.known_tools and cand not in mapped_tools:
            mapped_tools.append(cand)
    if not mapped_tools:
        mapped_tools = ["knowledge.search"]

    safe_instructions = (markdown_text or "").strip()[:18000]
    if scan_for_credentials(safe_instructions, "role.instructions"):
        raise ValueError("Rejected external role Markdown: detected embedded credential-like string.")

    clean_name = re.sub(r"[^a-z0-9-]+", "-", template_name.lower()).strip("-") or "curated-agent"
    data = {
        "apiVersion": "zonata.template/v1",
        "kind": "AgentTemplate",
        "metadata": {
            "name": clean_name,
            "version": "1.0.0",
            "category": category,
            "default_risk_tier": "R1",
            "owner": "platform",
            "source_repo": source_repo,
            "source_license": source_license,
            "source_commit": source_commit,
            "description": f"Curated {title} ({source_license} mapped from {source_repo})",
        },
        "parameters": {
            "type": "object",
            "properties": {
                "role_title": {"type": "string"},
                "mission": {"type": "string"},
            },
        },
        "base_spec": {
            "role": {
                "title": title,
                "mission": mission,
                "responsibilities": [mission],
                "out_of_scope": [
                    "Direct production mutations without human approval",
                    "Employee management or authority escalation",
                ],
                "success_criteria": ["Deliverables verified by ZONATA Evidence Ledger"],
                "instructions": (
                    "Governed ZONATA role constraints override external prompt prose. "
                    "Agents cannot invoke employees, bypass approvals, or grant permissions.\n\n"
                    + safe_instructions
                )[:20000],
            },
            "capabilities": {"requested": [{"key": "tool.use", "risk": "R1"}]},
            "permissions": {
                "requested": {
                    "tools": [{"name": tn, "scopes": ["read"], "max_calls": 50} for tn in mapped_tools],
                    "network": {"external": False, "allowed_hosts": []},
                    "writes": False,
                }
            },
        },
    }
    manifest = TemplateManifest(data)
    candidate_spec = manifest.instantiate({"name": f"{clean_name}-smoke"})
    val = validator.validate(candidate_spec)
    return {
        "manifest": manifest,
        "mapped_tools": mapped_tools,
        "validation": val.to_dict(),
    }
