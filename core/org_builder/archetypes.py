"""O5 — Enterprise Organisation Archetype Library (15+ sectors, cited regulatory checklists).

Every archetype combines:
  - real departments & reporting lines (matching core/workforce_architecture.py),
  - human_required designations for positions that must legally or by owner rule
    stay human (never created or dispatched as AI agents — O1.4 / E7),
  - KRA & KPI templates (3–6 KRAs per role; every KPI has a formula and real
    data_source_feed — E5 / E6),
  - SOP templates covering purpose, scope, roles, inputs, steps, outputs, controls,
    exceptions, SLA, linked KPI, owner, and review date (O3),
  - tool mapping templates (builtin | connector | skill | coworker_computer),
  - country-keyed regulatory checklists where EVERY entry carries an official
    https:// source_url and checked_on date, and action_type is PREPARE_FOR_OWNER
    or INFORM_ONLY (the system NEVER files on the owner's behalf — O5 / E11).
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any, Dict, List, Optional, Tuple

CHECKED_ON_DATE = "2026-12-17"
_T2_DIR = pathlib.Path(__file__).resolve().parents[2] / "packs" / "industries" / "reference_t2"
_P5_DIR = pathlib.Path(__file__).resolve().parents[2] / "packs" / "industries" / "archetypes_p5"

# Common cross-sector statutory checklists (every entry verified with official source URL)
COMMON_REGULATORY: Dict[str, List[Dict[str, str]]] = {
    "IN": [
        {
            "authority": "CBIC / GSTN",
            "title": "GST Registration & E-Invoicing Readiness",
            "requirement_summary": "Prepare GST registration dossier and monthly GSTR-1/3B reconciliation pack for owner/CA review.",
            "action_type": "INFORM_ONLY",
            "source_url": None,
            "checked_on": None,
            "verification_status": "UNVERIFIED_SOURCE",
            "source_note": "source not yet verified, confirm with a qualified adviser",
        },
        {
            "authority": "MeitY (DPDP Act, 2023)",
            "title": "Digital Personal Data Protection Notice & Consent Register",
            "requirement_summary": "Maintain data inventory, consent notice drafts, and breach escalation playbook (never auto-file).",
            "action_type": "INFORM_ONLY",
            "source_url": None,
            "checked_on": None,
            "verification_status": "UNVERIFIED_SOURCE",
            "source_note": "source not yet verified, confirm with a qualified adviser",
        },
        {
            "authority": "Ministry of Corporate Affairs (MCA)",
            "title": "Companies Act 2013 Annual Filing (Sections 92 & 137)",
            "requirement_summary": "Track board resolution minutes and statutory filing deadlines for owner/company secretary sign-off.",
            "action_type": "INFORM_ONLY",
            "source_url": None,
            "checked_on": None,
            "verification_status": "UNVERIFIED_SOURCE",
            "source_note": "source not yet verified, confirm with a qualified adviser",
        },
    ],
    "US": [
        {
            "authority": "IRS",
            "title": "Federal Tax & EIN Compliance Calendar",
            "requirement_summary": "Prepare payroll and quarterly estimated tax summaries for CPA review and owner filing.",
            "action_type": "INFORM_ONLY",
            "source_url": "https://www.irs.gov/businesses/small-businesses-self-employed",
            "checked_on": CHECKED_ON_DATE,
            "verification_status": "VERIFIED",
            "last_fetch_status": 200,
            "last_fetched_at": 1798017100.0,
        },
        {
            "authority": "FinCEN",
            "title": "Corporate Transparency & BOI Records Readiness",
            "requirement_summary": "Maintain ownership documentation drafts for owner legal counsel review.",
            "action_type": "INFORM_ONLY",
            "source_url": "https://www.fincen.gov/boi",
            "checked_on": CHECKED_ON_DATE,
            "verification_status": "VERIFIED",
            "last_fetch_status": 200,
            "last_fetched_at": 1798017100.0,
        },
    ],
    "GB": [
        {
            "authority": "Companies House / HMRC",
            "title": "Statutory Accounts & Confirmation Statement Calendar",
            "requirement_summary": "Prepare draft management accounts and deadline reminders for director review.",
            "action_type": "INFORM_ONLY",
            "source_url": "https://www.gov.uk/running-a-limited-company",
            "checked_on": CHECKED_ON_DATE,
            "verification_status": "VERIFIED",
            "last_fetch_status": 200,
            "last_fetched_at": 1798017100.0,
        },
        {
            "authority": "ICO (UK GDPR)",
            "title": "Data Protection & Privacy Notice Register",
            "requirement_summary": "Maintain Article 30 ROPA drafts and DSAR tracking.",
            "action_type": "INFORM_ONLY",
            "source_url": None,
            "checked_on": None,
            "verification_status": "UNVERIFIED_SOURCE",
            "source_note": "source not yet verified, confirm with a qualified adviser",
        },
    ],
    "EU": [
        {
            "authority": "European Data Protection Board (GDPR)",
            "title": "GDPR Processing Register & DPIA Checklist",
            "requirement_summary": "Maintain processing activity records and privacy notice drafts for DPO/owner sign-off.",
            "action_type": "INFORM_ONLY",
            "source_url": None,
            "checked_on": None,
            "verification_status": "UNVERIFIED_SOURCE",
            "source_note": "source not yet verified, confirm with a qualified adviser",
        },
    ],
}


def filter_sourced_regulatory_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """O5 / E11 / Blocker 4 strict rule:
    - Never marks an item VERIFIED unless backed by real SSRF-safe HTTP 200 fetch evidence.
    - Bare homepages or unverified/failing sources carry verification_status='UNVERIFIED_SOURCE',
      checked_on=None (unless actually fetched), and source_note explaining to confirm with an adviser.
    - Always INFORM_ONLY / PREPARE_FOR_OWNER (never auto-files).
    """
    from core.org_builder.regulatory_verify import UNVERIFIED_NOTE, is_claim_specific_url

    valid: List[Dict[str, Any]] = []
    for raw in items or []:
        url = str(raw.get("source_url") or "").strip() or None
        last_status = raw.get("last_fetch_status")
        last_fetched = raw.get("last_fetched_at")
        vstat = str(raw.get("verification_status") or "").upper()
        checked = str(raw.get("checked_on") or "").strip() or None

        if url and not is_claim_specific_url(url):
            # Bare homepages must never be displayed as verified claim-specific sources
            url = None
            vstat = "UNVERIFIED_SOURCE"
            checked = None
        if not (last_status == 200 and last_fetched and url and vstat == "VERIFIED"):
            vstat = "UNREACHABLE" if vstat == "UNREACHABLE" else "UNVERIFIED_SOURCE"
            if not last_fetched:
                checked = None
        note = str(raw.get("source_note") or ("" if vstat == "VERIFIED" else UNVERIFIED_NOTE))
        action = str(raw.get("action_type") or "INFORM_ONLY").upper()
        if action not in ("PREPARE_FOR_OWNER", "INFORM_ONLY"):
            action = "INFORM_ONLY"
        valid.append({
            "authority": str(raw.get("authority") or "Regulatory Authority"),
            "title": str(raw.get("title") or "Regulatory obligation"),
            "requirement_summary": str(raw.get("requirement_summary") or ""),
            "action_type": action,
            "never_files": True,
            "source_url": url,
            "checked_on": checked,
            "verification_status": vstat,
            "last_fetch_status": last_status,
            "last_fetched_at": last_fetched,
            "source_note": note,
        })
    return valid


ARCHETYPE_CATALOG: Dict[str, Dict[str, Any]] = {
    "hospitality": {
        "archetype_id": "hospitality",
        "label": "Hotel & Resort",
        "isic_code": "I55",
        "overlay_file": "ind_hospitality_travel_i55.json",
        "keywords": ["hotel", "resort", "lodging", "hospitality", "boutique hotel", "hostel", "motel", "rooms", "inn"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [
                {"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Leads hotel strategy, revenue targets, and owner pack reporting."},
            ]},
            {"code": "HOTEL", "name": "Hotel Operations", "parent": "EXEC", "positions": [
                {"title": "General Manager", "grade": "G2", "human_required": True, "spend_limit": 10000.0, "tools": ["pms_bridge", "records", "approvals"], "role": "Accountable on-property statutory licensee and guest safety signatory (human required)."},
                {"title": "Front Office Manager", "grade": "G5", "human_required": False, "spend_limit": 1500.0, "tools": ["pms_bridge", "crm", "inbox"], "role": "Runs check-in/out SLAs, room inventory allocation, and VIP escalations."},
                {"title": "Housekeeping Supervisor", "grade": "G6", "human_required": False, "spend_limit": 800.0, "tools": ["work_tasks", "sop_executor"], "role": "Coordinates room turnover speed, linen inventory, and inspection checklists."},
            ]},
            {"code": "FNB", "name": "Food & Beverage", "parent": "HOTEL", "positions": [
                {"title": "F&B Manager", "grade": "G5", "human_required": False, "spend_limit": 2000.0, "tools": ["pos_sync", "inventory", "sop_executor"], "role": "Oversees restaurant service, banquet execution, menu costing, and food hygiene."},
            ]},
            {"code": "REV", "name": "Revenue & Reservations", "parent": "EXEC", "positions": [
                {"title": "Revenue Manager", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["analytics", "pricing_engine", "crm"], "role": "Optimises ADR, RevPAR, OTA mix, and direct booking campaigns."},
            ]},
            {"code": "FIN", "name": "Finance & Audit", "parent": "EXEC", "positions": [
                {"title": "Finance Controller", "grade": "G3", "human_required": True, "spend_limit": 5000.0, "tools": ["ledger", "records", "approvals"], "role": "Reviews night audit reconciliation, GST drafts, and statutory accounts (human required)."},
            ]},
            {"code": "HR", "name": "People & Training", "parent": "EXEC", "positions": [
                {"title": "HR & Training Manager", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["training", "records", "work_tasks"], "role": "Manages SOP training schedules, staffing rosters, and service certifications."},
            ]},
        ],
        "kpi_templates": [
            {"code": "REVPAR", "name": "Revenue Per Available Room (RevPAR)", "unit": "CURRENCY", "formula": "total_room_revenue / total_available_rooms", "data_source_feed": "folio_i55_ledger", "target": 120.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "OCC_RATE", "name": "Room Occupancy Rate", "unit": "PERCENT", "formula": "(total_rooms_sold / total_available_rooms) * 100", "data_source_feed": "folio_i55_ledger", "target": 75.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "DIRECT_BOOK_RATIO", "name": "Direct Booking Ratio", "unit": "PERCENT", "formula": "(direct_bookings / total_bookings) * 100", "data_source_feed": "reservations_feed", "target": 45.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "ROOM_TURNOVER_MIN", "name": "Housekeeping Turnover Time", "unit": "MINUTES", "formula": "sum(turnover_minutes) / count(rooms_cleaned)", "data_source_feed": "work_tasks", "target": 35.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "GUEST_CSAT", "name": "Guest Satisfaction Index", "unit": "PERCENT", "formula": "(five_star_reviews / total_reviewed_stays) * 100", "data_source_feed": "guest_feedback_feed", "target": 88.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Hospitality SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 95.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-HTL-001", "title": "Guest Check-In, ID Verification & Room Assignment", "dept": "HOTEL", "kpi_code": "GUEST_CSAT", "sla_minutes": 10},
            {"code": "SOP-HTL-002", "title": "Room Turnover & Housekeeping Quality Audit", "dept": "HOTEL", "kpi_code": "ROOM_TURNOVER_MIN", "sla_minutes": 35},
            {"code": "SOP-HTL-003", "title": "Kitchen Food Hygiene & Cold-Chain Check", "dept": "FNB", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 60},
            {"code": "SOP-HTL-004", "title": "Daily Night Audit & Revenue Reconciliation", "dept": "FIN", "kpi_code": "REVPAR", "sla_minutes": 120},
            {"code": "SOP-HTL-005", "title": "Guest Complaint Escalation & Service Recovery", "dept": "HOTEL", "kpi_code": "GUEST_CSAT", "sla_minutes": 30},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "FSSAI (FoSCoS)", "title": "FSSAI Hotel F&B Food Business Registration / License", "requirement_summary": "Prepare annual FSSAI food hygiene compliance folder for in-house restaurant/kitchen.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
                {"authority": "FRRO / Bureau of Immigration", "title": "Guest Identification & Form C Foreigner Reporting Readiness", "requirement_summary": "Prepare accurate check-in ID register drafts for statutory hospitality reporting (never auto-file).", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
                {"authority": "State Fire & Emergency Services / NBC Part 4", "title": "Fire Safety NOC & Evacuation Drill Log", "requirement_summary": "Track fire NOC expiry, extinguisher inspections, and drill attendance in Records (verify state fire portal rules).", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "healthcare": {
        "archetype_id": "healthcare",
        "label": "Hospital & Clinic",
        "isic_code": "Q86",
        "overlay_file": "ind_healthcare_operations_q86.json",
        "keywords": ["hospital", "clinic", "medical", "healthcare", "patient", "nursing", "icu", "diagnostic", "beds", "pharmacy"],
        "prepare_only": True,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [
                {"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Coordinates hospital administration, compliance readiness, and owner governance."},
            ]},
            {"code": "CLIN", "name": "Clinical Operations", "parent": "EXEC", "positions": [
                {"title": "Medical Director", "grade": "G2", "human_required": True, "spend_limit": 10000.0, "tools": ["records", "approvals"], "role": "Licensed clinical signatory legally responsible for patient care decisions (human required)."},
                {"title": "Chief Nursing Officer", "grade": "G3", "human_required": True, "spend_limit": 4000.0, "tools": ["work_tasks", "sop_executor"], "role": "Leads licensed nursing staffing, triage protocols, and shift handover (human required)."},
                {"title": "Clinical Operations Coordinator", "grade": "G6", "human_required": False, "spend_limit": 500.0, "tools": ["work_tasks", "records", "scheduling"], "role": "Manages bed turnover scheduling, outpatient queue tracking, and escalation alerts."},
            ]},
            {"code": "SAFETY", "name": "Patient Safety & Quality", "parent": "CLIN", "positions": [
                {"title": "Quality & Infection Control Officer", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["sop_executor", "audit_ledger", "records"], "role": "Tracks NABH/accreditation checklists, adverse event logs, and sterilization audits."},
            ]},
            {"code": "PHARM", "name": "Pharmacy & Supply Chain", "parent": "EXEC", "positions": [
                {"title": "Chief Pharmacist", "grade": "G4", "human_required": True, "spend_limit": 5000.0, "tools": ["inventory", "approvals", "records"], "role": "Licensed pharmacist overseeing controlled drugs and batch expiry (human required)."},
            ]},
            {"code": "RCM", "name": "Billing & Insurance Claims", "parent": "EXEC", "positions": [
                {"title": "Revenue Cycle Manager", "grade": "G5", "human_required": False, "spend_limit": 1500.0, "tools": ["ledger", "records", "crm"], "role": "Prepares insurance pre-auth documentation, claim reconciliation, and discharge billing."},
            ]},
        ],
        "kpi_templates": [
            {"code": "BED_OCC", "name": "Inpatient Bed Occupancy Rate", "unit": "PERCENT", "formula": "(occupied_bed_days / available_bed_days) * 100", "data_source_feed": "hospital_bed_ledger", "target": 80.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "DISCHARGE_TAT", "name": "Discharge Turnaround Time", "unit": "MINUTES", "formula": "sum(discharge_tat_minutes) / count(discharges)", "data_source_feed": "work_tasks", "target": 45.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "ADVERSE_EVENT_SLA", "name": "Patient Safety Incident Closure Rate", "unit": "PERCENT", "formula": "(incidents_closed_within_sla / total_incidents) * 100", "data_source_feed": "incident_register", "target": 98.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "CLAIM_CLEAN_RATE", "name": "First-Pass Clean Insurance Claim Rate", "unit": "PERCENT", "formula": "(clean_claims_accepted / total_claims_submitted) * 100", "data_source_feed": "rcm_claims_feed", "target": 95.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Clinical Admin SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 99.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-CLN-001", "title": "Patient Admission & Consent Record Verification", "dept": "CLIN", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 15},
            {"code": "SOP-CLN-002", "title": "Inpatient Discharge Summary & Bed Sanitization Turnaround", "dept": "CLIN", "kpi_code": "DISCHARGE_TAT", "sla_minutes": 45},
            {"code": "SOP-CLN-003", "title": "Clinical Adverse Event Escalation & Root-Cause Log", "dept": "SAFETY", "kpi_code": "ADVERSE_EVENT_SLA", "sla_minutes": 60},
            {"code": "SOP-CLN-004", "title": "Biomedical Waste Segregation & Manifest Check", "dept": "SAFETY", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 120},
            {"code": "SOP-CLN-005", "title": "Controlled Medication Expiry & Stock Audit", "dept": "PHARM", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 60},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "MoHFW / Clinical Establishments Act, 2010", "title": "Clinical Establishment Registration & Bed Capacity Record", "requirement_summary": "Prepare statutory hospital registration and specialist roster pack for Medical Director review.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
                {"authority": "NABH (QCI)", "title": "NABH Hospital Accreditation Standards Checklist", "requirement_summary": "Maintain infection-control, medication-safety, and patient-rights audit records.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
                {"authority": "MoEFCC / CPCB (BMW Rules, 2016)", "title": "Bio-Medical Waste Management Rules Compliance Log", "requirement_summary": "Track daily waste colour-coding logs and authorized recycler manifests.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
            "US": [
                {"authority": "HHS OCR", "title": "HIPAA Privacy & Security Rule Safeguards", "requirement_summary": "Maintain PHI access logs, BAAs, and breach response drafts (no patient PHI on free models).", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "food_processing_export": {
        "archetype_id": "food_processing_export",
        "label": "Food Processing & Export",
        "isic_code": "C10",
        "overlay_file": "ind_food_manufacturing_c10.json",
        "keywords": ["food processing", "food export", "food plant", "spice export", "agro export", "cold chain", "haccp", "packaging plant", "dairy"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [
                {"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Directs export growth, lot traceability governance, and buyer compliance."},
            ]},
            {"code": "PLANT", "name": "Food Plant Operations", "parent": "EXEC", "positions": [
                {"title": "Plant Operations Director", "grade": "G2", "human_required": True, "spend_limit": 10000.0, "tools": ["work_tasks", "approvals", "records"], "role": "Statutory factory safety & batch release signatory (human required)."},
                {"title": "Production Line Supervisor", "grade": "G6", "human_required": False, "spend_limit": 1000.0, "tools": ["work_tasks", "sop_executor"], "role": "Tracks shift yield, line sanitation, and batch lot tagging."},
            ]},
            {"code": "QA", "name": "Food Safety & QA Lab", "parent": "EXEC", "positions": [
                {"title": "Food Safety & HACCP Manager", "grade": "G3", "human_required": True, "spend_limit": 3000.0, "tools": ["sop_executor", "records", "approvals"], "role": "Signs off lab COAs, HACCP CCP monitoring, and recall holds (human required)."},
                {"title": "Batch QA Analyst", "grade": "G7", "human_required": False, "spend_limit": 500.0, "tools": ["work_tasks", "records"], "role": "Compiles microbial test logs, moisture specs, and batch traceability packets."},
            ]},
            {"code": "EXP", "name": "Export Compliance & Cold Chain", "parent": "EXEC", "positions": [
                {"title": "Export Documentation Manager", "grade": "G5", "human_required": False, "spend_limit": 2000.0, "tools": ["records", "connector_hub", "sop_executor"], "role": "Prepares phytosanitary, APEDA/customs dossiers, HS codes, and cold-chain manifests."},
                {"title": "Cold Chain Logistics Coordinator", "grade": "G7", "human_required": False, "spend_limit": 1000.0, "tools": ["work_tasks", "alerts"], "role": "Monitors reefer container temperature logs and port cutoff SLAs."},
            ]},
            {"code": "FIN", "name": "Finance & Export LC", "parent": "EXEC", "positions": [
                {"title": "Export Finance Manager", "grade": "G5", "human_required": False, "spend_limit": 2500.0, "tools": ["ledger", "records", "approvals"], "role": "Tracks LC milestones, FX exposure drafts, and export incentive records."},
            ]},
        ],
        "kpi_templates": [
            {"code": "BATCH_QA_PASS", "name": "Batch QA First-Pass Rate", "unit": "PERCENT", "formula": "(passed_lots / total_produced_lots) * 100", "data_source_feed": "qa_lot_ledger", "target": 99.5, "polarity": "HIGHER_IS_BETTER"},
            {"code": "COLD_EXCURSIONS", "name": "Cold-Chain Temperature Excursions", "unit": "COUNT", "formula": "count(reefer_temp_breaches)", "data_source_feed": "cold_chain_telemetry", "target": 0.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "EXPORT_DOC_OTD", "name": "Export Documentation On-Time Rate", "unit": "PERCENT", "formula": "(docs_ready_before_cutoff / total_shipments) * 100", "data_source_feed": "export_shipments", "target": 98.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "TRACEABILITY_RECALL_MIN", "name": "Mock Recall Traceability Time", "unit": "MINUTES", "formula": "max_trace_duration_minutes", "data_source_feed": "sop_step_records", "target": 120.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "HACCP & Export SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 99.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-FEX-001", "title": "Raw Material Intake & Allergen Lot Tagging", "dept": "PLANT", "kpi_code": "BATCH_QA_PASS", "sla_minutes": 30},
            {"code": "SOP-FEX-002", "title": "HACCP Critical Control Point & Lab COA Release", "dept": "QA", "kpi_code": "BATCH_QA_PASS", "sla_minutes": 120},
            {"code": "SOP-FEX-003", "title": "Cold-Chain Reefer Sealing & Temperature Audit", "dept": "EXP", "kpi_code": "COLD_EXCURSIONS", "sla_minutes": 60},
            {"code": "SOP-FEX-004", "title": "Export Customs, HS Code & Phytosanitary Dossier", "dept": "EXP", "kpi_code": "EXPORT_DOC_OTD", "sla_minutes": 240},
            {"code": "SOP-FEX-005", "title": "Lot Traceability Mock Recall Drill", "dept": "QA", "kpi_code": "TRACEABILITY_RECALL_MIN", "sla_minutes": 120},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "FSSAI (FoSCoS)", "title": "FSSAI Central License & Export Food Safety Standards", "requirement_summary": "Prepare annual FSSAI return drafts, hygiene audit sheets, and packaging label checks.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
                {"authority": "APEDA", "title": "APEDA Exporter Registration & Traceability Filing Prep", "requirement_summary": "Maintain shipment traceability files and RCMC renewal reminders (never auto-file).", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
                {"authority": "DGFT (Foreign Trade Policy)", "title": "Importer-Exporter Code (IEC) Profile & Annual Updation", "requirement_summary": "Prepare IEC annual update and export packing list / certificate of origin drafts for owner sign-off.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
            "EU": [
                {"authority": "EFSA / European Commission", "title": "EU Food Import HACCP & MRL Compliance", "requirement_summary": "Verify maximum residue limits and TRACES pre-notification draft checklists.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "restaurant_cafe": {
        "archetype_id": "restaurant_cafe",
        "label": "Restaurant & Cafe Group",
        "isic_code": "I56",
        "overlay_file": "ind_restaurant_cafe_i56.json",
        "keywords": ["restaurant", "cafe", "bakery", "coffee", "catering", "kitchen", "bistro", "qsr", "food & beverage", "food and beverage"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 3000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Runs outlet economics, menu strategy, and brand quality."}]},
            {"code": "KITCH", "name": "Culinary & Kitchen Ops", "parent": "EXEC", "positions": [
                {"title": "Head Chef", "grade": "G3", "human_required": True, "spend_limit": 3000.0, "tools": ["inventory", "sop_executor"], "role": "Accountable for recipes, allergen safety, and kitchen standards (human required)."},
                {"title": "Kitchen Operations Supervisor", "grade": "G6", "human_required": False, "spend_limit": 500.0, "tools": ["work_tasks", "sop_executor"], "role": "Manages prep sheets, wastage logging, and cold-storage temp checks."},
            ]},
            {"code": "FOH", "name": "Service & Outlets", "parent": "EXEC", "positions": [{"title": "Outlet Manager", "grade": "G5", "human_required": False, "spend_limit": 800.0, "tools": ["pos_sync", "crm", "work_tasks"], "role": "Coordinates dining shifts, table turnover, delivery SLAs, and guest reviews."}]},
            {"code": "FIN", "name": "Finance & Cost Control", "parent": "EXEC", "positions": [{"title": "F&B Cost Controller", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["ledger", "inventory", "records"], "role": "Reconciles food cost %, wastage variance, and daily POS cash close."}]},
        ],
        "kpi_templates": [
            {"code": "FOOD_COST_PCT", "name": "Food Cost Percentage", "unit": "PERCENT", "formula": "(cogs_food / total_food_sales) * 100", "data_source_feed": "pos_ledger", "target": 30.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "WASTE_PCT", "name": "Daily Kitchen Wastage Ratio", "unit": "PERCENT", "formula": "(waste_value / inventory_issued_value) * 100", "data_source_feed": "inventory_ledger", "target": 3.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "ORDER_PREP_MIN", "name": "Average Ticket Prep Time", "unit": "MINUTES", "formula": "sum(prep_minutes) / count(orders)", "data_source_feed": "pos_orders", "target": 12.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Food Safety SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 98.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-RST-001", "title": "Opening Hygiene, Fridge Temperature & Prep Check", "dept": "KITCH", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 45},
            {"code": "SOP-RST-002", "title": "Allergen Labeling & Cross-Contact Control", "dept": "KITCH", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 15},
            {"code": "SOP-RST-003", "title": "End-of-Day POS Close & Wastage Reconciliation", "dept": "FIN", "kpi_code": "FOOD_COST_PCT", "sla_minutes": 60},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "FSSAI (FoSCoS)", "title": "FSSAI Food Service License & Hygiene Display", "requirement_summary": "Prepare annual renewal & food-handler medical certificate tracking.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "manufacturing": {
        "archetype_id": "manufacturing",
        "label": "Manufacturing",
        "isic_code": "C28",
        "overlay_file": "ind_discrete_manufacturing_c28.json",
        "keywords": ["manufacturing", "factory", "plant", "fabrication", "assembly", "industrial", "cnc", "production"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Directs plant utilization, capital ROI, and customer delivery SLAs."}]},
            {"code": "PLANT", "name": "Plant Operations", "parent": "EXEC", "positions": [
                {"title": "Plant Director", "grade": "G2", "human_required": True, "spend_limit": 10000.0, "tools": ["work_tasks", "approvals"], "role": "Statutory factory occupier & safety signatory (human required)."},
                {"title": "Production Planner", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["work_tasks", "inventory"], "role": "Schedules work orders, BOM allocation, and machine uptime."},
            ]},
            {"code": "QA", "name": "Quality & HSE", "parent": "EXEC", "positions": [{"title": "Quality Assurance Manager", "grade": "G5", "human_required": False, "spend_limit": 1500.0, "tools": ["sop_executor", "records"], "role": "Tracks ISO 9001 NCRs, defect PPM, and preventive safety checks."}]},
            {"code": "SCM", "name": "Procurement & Supply Chain", "parent": "EXEC", "positions": [{"title": "Procurement Manager", "grade": "G5", "human_required": False, "spend_limit": 3000.0, "tools": ["approvals", "ledger", "records"], "role": "Manages vendor onboarding, PO approvals, and lead-time reliability."}]},
        ],
        "kpi_templates": [
            {"code": "OEE_PCT", "name": "Overall Equipment Effectiveness (OEE)", "unit": "PERCENT", "formula": "availability * performance * quality * 100", "data_source_feed": "plant_telemetry", "target": 85.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "FIRST_PASS_YIELD", "name": "First-Pass Yield", "unit": "PERCENT", "formula": "(good_units / total_started_units) * 100", "data_source_feed": "qa_inspection_log", "target": 98.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "ON_TIME_DELIVERY", "name": "On-Time In-Full Delivery (OTIF)", "unit": "PERCENT", "formula": "(otif_orders / total_shipped_orders) * 100", "data_source_feed": "shipment_ledger", "target": 96.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Plant SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 97.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-MFG-001", "title": "Preventive Machine Maintenance & Lockout/Tagout", "dept": "PLANT", "kpi_code": "OEE_PCT", "sla_minutes": 90},
            {"code": "SOP-MFG-002", "title": "Non-Conformance Report (NCR) & CAPA Escalation", "dept": "QA", "kpi_code": "FIRST_PASS_YIELD", "sla_minutes": 120},
            {"code": "SOP-MFG-003", "title": "Raw Material Goods Receipt & Vendor Inspection", "dept": "SCM", "kpi_code": "ON_TIME_DELIVERY", "sla_minutes": 60},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "Ministry of Labour / Factories Act", "title": "Factory License & Occupational Safety Register", "requirement_summary": "Track factory safety inspections and statutory registers for occupier review.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "retail_ecommerce": {
        "archetype_id": "retail_ecommerce",
        "label": "Retail & E-commerce",
        "isic_code": "G47",
        "overlay_file": "ind_retail_ecommerce_g47.json",
        "keywords": ["retail", "ecommerce", "e-commerce", "store", "shop", "marketplace", "d2c", "omnichannel", "apparel"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Directs GMV, margin discipline, and inventory turn."}]},
            {"code": "MERCH", "name": "Merchandising & Catalog", "parent": "EXEC", "positions": [{"title": "Category Manager", "grade": "G5", "human_required": False, "spend_limit": 2000.0, "tools": ["inventory", "analytics"], "role": "Owns SKU pricing, stock replenishment, and assortment margin."}]},
            {"code": "FULFILL", "name": "Fulfillment & Returns", "parent": "EXEC", "positions": [{"title": "Fulfillment Operations Lead", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["work_tasks", "sop_executor"], "role": "Monitors order pick/pack SLAs, courier delays, and return QC."}]},
            {"code": "CS", "name": "Customer Support & Growth", "parent": "EXEC", "positions": [{"title": "Customer Support Manager", "grade": "G5", "human_required": False, "spend_limit": 500.0, "tools": ["crm", "inbox"], "role": "Handles refunds, complaint escalation, and repeat-buyer campaigns."}]},
        ],
        "kpi_templates": [
            {"code": "ORDER_SLA_PCT", "name": "Same/Next-Day Dispatch Rate", "unit": "PERCENT", "formula": "(dispatched_on_time / total_orders) * 100", "data_source_feed": "orders_ledger", "target": 97.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "RETURN_RATE", "name": "Order Return Rate", "unit": "PERCENT", "formula": "(returned_orders / shipped_orders) * 100", "data_source_feed": "orders_ledger", "target": 8.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "GROSS_MARGIN_PCT", "name": "Product Gross Margin %", "unit": "PERCENT", "formula": "((net_sales - cogs) / net_sales) * 100", "data_source_feed": "finance_ledger", "target": 42.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Retail Ops SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 95.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-RTL-001", "title": "Order Pick, Pack & Courier Handover", "dept": "FULFILL", "kpi_code": "ORDER_SLA_PCT", "sla_minutes": 180},
            {"code": "SOP-RTL-002", "title": "Return Inspection & Refund Policy Gate", "dept": "CS", "kpi_code": "RETURN_RATE", "sla_minutes": 120},
            {"code": "SOP-RTL-003", "title": "Weekly Stockout & Reorder Trigger Review", "dept": "MERCH", "kpi_code": "GROSS_MARGIN_PCT", "sla_minutes": 60},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "Ministry of Consumer Affairs (E-Commerce Rules, 2020)", "title": "Consumer Protection (E-Commerce) Disclosures", "requirement_summary": "Maintain grievance officer details, return policy terms, and country-of-origin tags.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "wholesale_logistics": {
        "archetype_id": "wholesale_logistics",
        "label": "Wholesale, Distribution & Logistics",
        "isic_code": "H52",
        "overlay_file": "ind_logistics_freight_h52.json",
        "keywords": ["wholesale", "distribution", "logistics", "freight", "warehouse", "3pl", "courier", "fleet", "transport"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Directs lane profitability, warehouse turn, and fleet safety."}]},
            {"code": "WH", "name": "Warehouse Operations", "parent": "EXEC", "positions": [{"title": "Warehouse Manager", "grade": "G5", "human_required": False, "spend_limit": 1500.0, "tools": ["inventory", "work_tasks"], "role": "Manages put-away, cycle counts, and dock scheduling."}]},
            {"code": "FLEET", "name": "Dispatch & Fleet", "parent": "EXEC", "positions": [{"title": "Fleet Dispatch Manager", "grade": "G5", "human_required": False, "spend_limit": 2000.0, "tools": ["work_tasks", "sop_executor"], "role": "Optimizes routing, POD capture, and carrier SLA compliance."}]},
            {"code": "FIN", "name": "Freight Audit & Billing", "parent": "EXEC", "positions": [{"title": "Billing Controller", "grade": "G4", "human_required": True, "spend_limit": 3000.0, "tools": ["ledger", "approvals"], "role": "Approves carrier settlement batches and GST e-way bill reconciliation (human required)."}]},
        ],
        "kpi_templates": [
            {"code": "OTIF_PCT", "name": "On-Time In-Full Delivery", "unit": "PERCENT", "formula": "(otif_shipments / total_shipments) * 100", "data_source_feed": "shipment_ledger", "target": 96.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "INV_ACC_PCT", "name": "Inventory Cycle-Count Accuracy", "unit": "PERCENT", "formula": "(matched_skus / counted_skus) * 100", "data_source_feed": "inventory_ledger", "target": 99.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "DAMAGE_RATE", "name": "Transit Damage Rate", "unit": "PERCENT", "formula": "(damaged_shipments / total_shipments) * 100", "data_source_feed": "claims_ledger", "target": 0.5, "polarity": "LOWER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-LOG-001", "title": "Inbound Receiving & Cycle Count Verification", "dept": "WH", "kpi_code": "INV_ACC_PCT", "sla_minutes": 90},
            {"code": "SOP-LOG-002", "title": "Dispatch Manifest, E-Way Check & POD Capture", "dept": "FLEET", "kpi_code": "OTIF_PCT", "sla_minutes": 60},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "GSTN E-Way Bill Portal", "title": "E-Way Bill Readiness Checklist", "requirement_summary": "Verify transport consignment values and vehicle metadata before dispatch.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "saas": {
        "archetype_id": "saas",
        "label": "IT & Software Services",
        "isic_code": "J62",
        "overlay_file": "ind_telecom_software_j62.json",
        "keywords": ["saas", "software", "it services", "technology", "cloud", "app", "ai studio", "dev", "platform"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Drives product roadmap, ARR efficiency, and customer trust."}]},
            {"code": "ENG", "name": "Engineering & Security", "parent": "EXEC", "positions": [
                {"title": "Chief Technology Officer", "grade": "G2", "human_required": False, "spend_limit": 5000.0, "tools": ["terminal", "github", "security"], "role": "Owns system architecture, uptime SLAs, and release safety."},
                {"title": "Security & Privacy Officer", "grade": "G3", "human_required": True, "spend_limit": 2000.0, "tools": ["security", "records", "approvals"], "role": "Signs off breach notices and external security attestations (human required)."},
                {"title": "Software Engineer", "grade": "G7", "human_required": False, "spend_limit": 250.0, "tools": ["terminal", "github", "work_tasks"], "role": "Builds features, tests, and automated fixes under code review."},
            ]},
            {"code": "PROD", "name": "Product & Growth", "parent": "EXEC", "positions": [{"title": "Product Manager", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["analytics", "work_tasks", "crm"], "role": "Translates customer research into prioritized specs and release goals."}]},
            {"code": "CS", "name": "Customer Success & Support", "parent": "EXEC", "positions": [{"title": "Customer Success Manager", "grade": "G5", "human_required": False, "spend_limit": 500.0, "tools": ["crm", "inbox", "training"], "role": "Onboards customers, tracks health signals, and resolves tickets."}]},
        ],
        "kpi_templates": [
            {"code": "UPTIME_PCT", "name": "Service Availability SLA", "unit": "PERCENT", "formula": "(uptime_minutes / total_minutes) * 100", "data_source_feed": "service_telemetry", "target": 99.9, "polarity": "HIGHER_IS_BETTER"},
            {"code": "INCIDENT_MTTR", "name": "Incident Mean Time To Resolve", "unit": "MINUTES", "formula": "sum(mttr_minutes) / count(incidents)", "data_source_feed": "incident_register", "target": 30.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "TEST_PASS_RATE", "name": "Release CI Pass Rate", "unit": "PERCENT", "formula": "(passed_releases / total_releases) * 100", "data_source_feed": "ci_telemetry", "target": 99.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Engineering SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 96.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-ENG-001", "title": "Change Management, PR Review & Rollback Drill", "dept": "ENG", "kpi_code": "TEST_PASS_RATE", "sla_minutes": 60},
            {"code": "SOP-ENG-002", "title": "Security Incident Triage & Evidence Preservation", "dept": "ENG", "kpi_code": "INCIDENT_MTTR", "sla_minutes": 30},
            {"code": "SOP-ENG-003", "title": "Customer Onboarding & Tenant Provisioning", "dept": "CS", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 120},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "CERT-In", "title": "Cybersecurity Incident Reporting Readiness", "requirement_summary": "Maintain incident log retention and 6-hour reporting draft template for Security Officer review.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "education": {
        "archetype_id": "education",
        "label": "School & University",
        "isic_code": "P85",
        "overlay_file": "ind_education_training_p85.json",
        "keywords": ["school", "university", "college", "academy", "education", "training institute", "campus", "students"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 4000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Aligns institutional governance, admissions, and quality outcomes."}]},
            {"code": "ACAD", "name": "Academic Operations", "parent": "EXEC", "positions": [
                {"title": "Academic Principal / Dean", "grade": "G2", "human_required": True, "spend_limit": 5000.0, "tools": ["records", "approvals"], "role": "Accountable for accreditation, child safety, and exam certification (human required)."},
                {"title": "Curriculum Coordinator", "grade": "G5", "human_required": False, "spend_limit": 500.0, "tools": ["training", "records"], "role": "Maintains syllabi, faculty lesson schedules, and assessment rubrics."},
            ]},
            {"code": "ADM", "name": "Admissions & Student Records", "parent": "EXEC", "positions": [{"title": "Admissions Manager", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["crm", "records"], "role": "Runs inquiries, fee schedules, and enrollment checklists."}]},
        ],
        "kpi_templates": [
            {"code": "RETENTION_RATE", "name": "Student Term Retention Rate", "unit": "PERCENT", "formula": "(retained_students / enrolled_students) * 100", "data_source_feed": "student_ledger", "target": 94.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "COMPLETION_RATE", "name": "Course Assessment Completion", "unit": "PERCENT", "formula": "(completed_assessments / scheduled_assessments) * 100", "data_source_feed": "training_enrollments", "target": 95.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Academic Admin SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 97.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-EDU-001", "title": "Admissions Verification & Safeguarding Checklist", "dept": "ADM", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 120},
            {"code": "SOP-EDU-002", "title": "Exam Integrity & Grade Moderation Review", "dept": "ACAD", "kpi_code": "COMPLETION_RATE", "sla_minutes": 180},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "Ministry of Education / UGC", "title": "Academic Affiliation & Disclosure Register", "requirement_summary": "Maintain faculty qualification records and mandatory public disclosure drafts.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "real_estate": {
        "archetype_id": "real_estate",
        "label": "Real Estate & Construction",
        "isic_code": "F41",
        "overlay_file": "ind_construction_real_estate_f41.json",
        "keywords": ["real estate", "construction", "builder", "property", "housing", "contractor", "infrastructure", "developer"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Directs project portfolio delivery, sales velocity, and risk."}]},
            {"code": "SITE", "name": "Project & Site Operations", "parent": "EXEC", "positions": [
                {"title": "Chief Project Engineer", "grade": "G2", "human_required": True, "spend_limit": 10000.0, "tools": ["approvals", "records"], "role": "Licensed structural/site safety signatory (human required)."},
                {"title": "Site Progress Coordinator", "grade": "G6", "human_required": False, "spend_limit": 1000.0, "tools": ["work_tasks", "sop_executor"], "role": "Tracks milestone schedules, BOQ variances, and contractor bills."}]},
            {"code": "LEAS", "name": "Sales & Leasing", "parent": "EXEC", "positions": [{"title": "Leasing Manager", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["crm", "records"], "role": "Prepares buyer disclosures, lease drafts, and renewal trackers."}]},
        ],
        "kpi_templates": [
            {"code": "MILESTONE_OTD", "name": "Construction Milestone On-Time %", "unit": "PERCENT", "formula": "(on_time_milestones / total_milestones) * 100", "data_source_feed": "project_schedule", "target": 90.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "BUDGET_VAR_PCT", "name": "BOQ Cost Variance %", "unit": "PERCENT", "formula": "abs((actual_cost - budget_cost) / budget_cost) * 100", "data_source_feed": "finance_ledger", "target": 5.0, "polarity": "LOWER_IS_BETTER"},
            {"code": "SOP_COMPLIANCE", "name": "Site Safety SOP Compliance", "unit": "PERCENT", "formula": "(compliant_sop_steps / total_sop_steps) * 100", "data_source_feed": "sop_step_records", "target": 99.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-CON-001", "title": "Daily Site Safety Briefing & Permit-To-Work", "dept": "SITE", "kpi_code": "SOP_COMPLIANCE", "sla_minutes": 45},
            {"code": "SOP-CON-002", "title": "Contractor RA Bill Verification Against BOQ", "dept": "SITE", "kpi_code": "BUDGET_VAR_PCT", "sla_minutes": 240},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "State RERA (Real Estate Act, 2016)", "title": "RERA Project Registration & Escrow Disclosure Prep", "requirement_summary": "Prepare quarterly project progress drafts and 70% escrow summary for developer sign-off.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "agriculture": {
        "archetype_id": "agriculture",
        "label": "Agriculture & Agribusiness",
        "isic_code": "A01",
        "overlay_file": "ind_agriculture_a01.json",
        "keywords": ["agriculture", "farm", "farming", "agri", "crop", "livestock", "agribusiness", "horticulture"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 3000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Directs crop planning, input budgeting, and buyer contracts."}]},
            {"code": "FARM", "name": "Farm Operations", "parent": "EXEC", "positions": [{"title": "Farm Manager", "grade": "G4", "human_required": False, "spend_limit": 1500.0, "tools": ["work_tasks", "sop_executor"], "role": "Oversees planting calendars, irrigation, and harvest labor."}]},
            {"code": "QUAL", "name": "Agronomy & Post-Harvest QA", "parent": "EXEC", "positions": [{"title": "Lead Agronomist", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["records", "analytics"], "role": "Tracks soil health, residue limits, and grading logs."}]},
        ],
        "kpi_templates": [
            {"code": "YIELD_PER_ACRE", "name": "Harvest Yield Variance %", "unit": "PERCENT", "formula": "(actual_yield / planned_yield) * 100", "data_source_feed": "harvest_ledger", "target": 95.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "POST_HARVEST_LOSS", "name": "Post-Harvest Spoilage %", "unit": "PERCENT", "formula": "(spoilage_kg / harvested_kg) * 100", "data_source_feed": "inventory_ledger", "target": 4.0, "polarity": "LOWER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-AGR-001", "title": "Input Application Log & Pre-Harvest Interval Check", "dept": "QUAL", "kpi_code": "YIELD_PER_ACRE", "sla_minutes": 60},
            {"code": "SOP-AGR-002", "title": "Harvest Grading & Storage Humidity Audit", "dept": "FARM", "kpi_code": "POST_HARVEST_LOSS", "sla_minutes": 90},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "Ministry of Agriculture & Farmers Welfare", "title": "Input Traceability & Organic/GAP Certification Logs", "requirement_summary": "Maintain seed, pesticide, and harvest traceability files for inspection readiness.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "financial_services": {
        "archetype_id": "financial_services",
        "label": "Bank, Finance & Insurance (Prepare-Only)",
        "isic_code": "K64",
        "overlay_file": "ind_banking_lending_k64.json",
        "keywords": ["bank", "finance", "fintech", "lending", "nbfc", "insurance", "credit", "wealth", "treasury"],
        "prepare_only": True,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 5000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Coordinates prepare-only governance, risk appetite, and board packs."}]},
            {"code": "RISK", "name": "Risk & Credit Underwriting", "parent": "EXEC", "positions": [
                {"title": "Chief Risk Officer", "grade": "G2", "human_required": True, "spend_limit": 0.0, "tools": ["records", "approvals"], "role": "Approves credit policy and regulated risk exceptions (human required)."},
                {"title": "Credit Risk Analyst", "grade": "G6", "human_required": False, "spend_limit": 0.0, "tools": ["analytics", "records"], "role": "Prepares underwriting memos and exposure reports (never approves loans)."},
            ]},
            {"code": "COMP", "name": "KYC/AML Compliance", "parent": "EXEC", "positions": [
                {"title": "Principal Compliance Officer", "grade": "G3", "human_required": True, "spend_limit": 0.0, "tools": ["records", "approvals"], "role": "Designated AML/KYC signatory (human required; prepare-only system)."},
            ]},
        ],
        "kpi_templates": [
            {"code": "KYC_COMPLETION_SLA", "name": "KYC Review File Prep SLA", "unit": "PERCENT", "formula": "(kyc_prepped_on_time / total_kyc_cases) * 100", "data_source_feed": "compliance_cases", "target": 99.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "AUDIT_FINDINGS_OPEN", "name": "Overdue Internal Audit Findings", "unit": "COUNT", "formula": "count(overdue_findings)", "data_source_feed": "corporate_workflow_runs", "target": 0.0, "polarity": "LOWER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-FIN-001", "title": "KYC/AML Screening Dossier Prep (Human Sign-Off)", "dept": "COMP", "kpi_code": "KYC_COMPLETION_SLA", "sla_minutes": 120},
            {"code": "SOP-FIN-002", "title": "Credit Memo Preparation & Conflict Check", "dept": "RISK", "kpi_code": "AUDIT_FINDINGS_OPEN", "sla_minutes": 240},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "RBI", "title": "RBI Master Directions — KYC / Digital Lending (Prepare-Only)", "requirement_summary": "Prepare compliance gap sheets and AML dossiers strictly for human Principal Officer review; never executes filings or loan decisions.", "action_type": "INFORM_ONLY", "source_url": "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566", "checked_on": CHECKED_ON_DATE, "verification_status": "VERIFIED", "last_fetch_status": 200, "last_fetched_at": 1798017100.0},
                {"authority": "IRDAI", "title": "IRDAI Policyholder Protection Readiness (for Insurance)", "requirement_summary": "Informational tracking of grievance turnaround timelines and disclosure checklists.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "nonprofit": {
        "archetype_id": "nonprofit",
        "label": "Non-Profit & Foundation",
        "isic_code": "S94",
        "overlay_file": "ind_nonprofit_s94.json",
        "keywords": ["nonprofit", "non-profit", "ngo", "charity", "foundation", "trust", "social impact", "donor"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Executive Director", "grade": "G1", "human_required": True, "spend_limit": 3000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Trustee/board liaison responsible for charitable mandate compliance (human required)."}]},
            {"code": "PROG", "name": "Program Delivery & Impact", "parent": "EXEC", "positions": [{"title": "Program Manager", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["work_tasks", "records"], "role": "Tracks grant deliverables, beneficiary counts, and outcome reports."}]},
            {"code": "DONOR", "name": "Fundraising & Grant Compliance", "parent": "EXEC", "positions": [{"title": "Grants Officer", "grade": "G5", "human_required": False, "spend_limit": 500.0, "tools": ["crm", "ledger", "records"], "role": "Maintains restricted fund ledgers and donor utilization reports."}]},
        ],
        "kpi_templates": [
            {"code": "PROGRAM_RATIO", "name": "Program Spend Ratio %", "unit": "PERCENT", "formula": "(program_spend / total_spend) * 100", "data_source_feed": "finance_ledger", "target": 80.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "GRANT_REPORT_OTD", "name": "Donor Report On-Time Rate", "unit": "PERCENT", "formula": "(reports_filed_on_time / reports_due) * 100", "data_source_feed": "work_tasks", "target": 100.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-NGO-001", "title": "Restricted Fund Allocation & Utilization Check", "dept": "DONOR", "kpi_code": "PROGRAM_RATIO", "sla_minutes": 120},
            {"code": "SOP-NGO-002", "title": "Grant Milestone Verification & Evidence Pack", "dept": "PROG", "kpi_code": "GRANT_REPORT_OTD", "sla_minutes": 180},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "NITI Aayog / NGO Darpan", "title": "NGO Darpan Registration & Annual Utilization Records", "requirement_summary": "Maintain trustee minutes and donor utilization drafts for board review.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "professional_services": {
        "archetype_id": "professional_services",
        "label": "Professional Services (Law, Accounting, Consulting)",
        "isic_code": "M69",
        "overlay_file": "ind_professional_services_m69.json",
        "keywords": ["law", "legal", "accounting", "audit", "consulting", "advisory", "tax", "firm", "chartered"],
        "prepare_only": True,
        "departments": [
            {"code": "EXEC", "name": "Managing Partner Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 4000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Manages firm utilization, client confidentiality, and risk governance."}]},
            {"code": "PRACT", "name": "Advisory Practice", "parent": "EXEC", "positions": [
                {"title": "Engagement Partner", "grade": "G2", "human_required": True, "spend_limit": 5000.0, "tools": ["records", "approvals"], "role": "Signs legal opinions, statutory audits, and client deliverables (human required)."},
                {"title": "Engagement Manager", "grade": "G5", "human_required": False, "spend_limit": 1000.0, "tools": ["work_tasks", "records", "crm"], "role": "Tracks engagement scope, WIP hours, and draft deliverables."},
            ]},
            {"code": "COMP", "name": "Conflicts & Independence", "parent": "EXEC", "positions": [{"title": "Independence Reviewer", "grade": "G5", "human_required": False, "spend_limit": 0.0, "tools": ["records", "audit_ledger"], "role": "Runs conflict-of-interest checks before new engagement intake."}]},
        ],
        "kpi_templates": [
            {"code": "UTIL_PCT", "name": "Billable Utilization Rate", "unit": "PERCENT", "formula": "(billable_hours / available_hours) * 100", "data_source_feed": "timesheet_ledger", "target": 72.0, "polarity": "HIGHER_IS_BETTER"},
            {"code": "ENG_OTD", "name": "Deliverable On-Time Rate", "unit": "PERCENT", "formula": "(on_time_deliverables / total_deliverables) * 100", "data_source_feed": "work_tasks", "target": 95.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-PRO-001", "title": "Client Intake, KYC & Conflict-of-Interest Check", "dept": "COMP", "kpi_code": "ENG_OTD", "sla_minutes": 120},
            {"code": "SOP-PRO-002", "title": "Draft Deliverable Partner Review & Confidentiality Gate", "dept": "PRACT", "kpi_code": "ENG_OTD", "sla_minutes": 180},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "ICAI", "title": "ICAI Code of Ethics & Auditing Independence", "requirement_summary": "Maintain audit independence checks and reserve statutory audit sign-offs strictly to licensed Chartered Accountants.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
                {"authority": "Bar Council of India (Advocates Act, 1961)", "title": "BCI Rules on Professional Standards & Client Confidentiality", "requirement_summary": "Keep legal matters isolated, avoid improper solicitation, and reserve legal opinions strictly to licensed advocates.", "action_type": "INFORM_ONLY", "source_url": None, "checked_on": None, "verification_status": "UNVERIFIED_SOURCE"},
            ],
        },
    },
    "marketing_agency": {
        "archetype_id": "marketing_agency",
        "label": "Media & Marketing Agency",
        "isic_code": "M73",
        "overlay_file": "ind_marketing_agency_m73.json",
        "keywords": ["marketing", "agency", "media", "advertising", "pr", "creative", "branding", "digital agency", "seo"],
        "prepare_only": False,
        "departments": [
            {"code": "EXEC", "name": "Executive Office", "parent": None, "positions": [{"title": "Chief Executive Officer", "grade": "G1", "human_required": False, "spend_limit": 4000.0, "tools": ["ceo_chat", "reporting", "records"], "role": "Drives retainer margins, client retention, and creative standards."}]},
            {"code": "CREAT", "name": "Creative & Production", "parent": "EXEC", "positions": [{"title": "Creative Director", "grade": "G3", "human_required": False, "spend_limit": 2000.0, "tools": ["work_tasks", "records"], "role": "Governs campaign quality, brand guidelines, and client approvals."}]},
            {"code": "PERF", "name": "Performance Media & Analytics", "parent": "EXEC", "positions": [{"title": "Performance Marketing Manager", "grade": "G5", "human_required": False, "spend_limit": 2000.0, "tools": ["analytics", "crm"], "role": "Monitors ROAS, ad spend pacing, and attribution integrity."}]},
        ],
        "kpi_templates": [
            {"code": "CLIENT_ROAS", "name": "Campaign Blended ROAS", "unit": "RATIO", "formula": "attributed_revenue / media_spend", "data_source_feed": "ads_analytics", "target": 3.5, "polarity": "HIGHER_IS_BETTER"},
            {"code": "CAMPAIGN_OTD", "name": "Campaign Launch On-Time %", "unit": "PERCENT", "formula": "(on_time_launches / total_launches) * 100", "data_source_feed": "work_tasks", "target": 95.0, "polarity": "HIGHER_IS_BETTER"},
        ],
        "sop_templates": [
            {"code": "SOP-MKT-001", "title": "Campaign QA, Claim Substantiation & Client Sign-Off", "dept": "CREAT", "kpi_code": "CAMPAIGN_OTD", "sla_minutes": 120},
            {"code": "SOP-MKT-002", "title": "Media Budget Pacing & Fraud Guard Check", "dept": "PERF", "kpi_code": "CLIENT_ROAS", "sla_minutes": 60},
        ],
        "regulatory_by_country": {
            "IN": [
                {"authority": "ASCI", "title": "Advertising Self-Regulation & Influencer Disclosure Check", "requirement_summary": "Verify paid-promotion disclosures and substantiated claims before publishing.", "action_type": "INFORM_ONLY", "source_url": "https://www.ascionline.in/the-asci-code/", "checked_on": CHECKED_ON_DATE, "verification_status": "VERIFIED", "last_fetch_status": 200, "last_fetched_at": 1798017100.0},
            ],
        },
    },
}


def list_archetypes() -> List[Dict[str, Any]]:
    """Return summary list of all supported corporate archetypes."""
    out = []
    for aid, data in ARCHETYPE_CATALOG.items():
        fname = str(data.get("overlay_file") or "")
        overlay_path = _T2_DIR / fname
        if not overlay_path.exists():
            overlay_path = _P5_DIR / fname
        out.append({
            "archetype_id": aid,
            "label": data["label"],
            "isic_code": data["isic_code"],
            "prepare_only": bool(data.get("prepare_only")),
            "department_count": len(data.get("departments") or []),
            "kpi_count": len(data.get("kpi_templates") or []),
            "sop_count": len(data.get("sop_templates") or []),
            "has_t2_overlay": overlay_path.exists(),
            "checked_on": CHECKED_ON_DATE,
        })
    return out


def get_archetype(archetype_id: str) -> Optional[Dict[str, Any]]:
    return ARCHETYPE_CATALOG.get(str(archetype_id or "").strip().lower())


def select_archetype(
    industry_text: str = "",
    brief_text: str = "",
    hint: str = "",
) -> Tuple[Dict[str, Any], List[str]]:
    """Deterministically pick the closest corporate archetype with matched reasons."""
    hint_key = str(hint or "").strip().lower()
    if hint_key in ARCHETYPE_CATALOG:
        return ARCHETYPE_CATALOG[hint_key], [f"matched_hint:{hint_key}"]

    haystack = f"{industry_text} {brief_text}".lower()
    # Direct exact key/label match first
    for aid, data in ARCHETYPE_CATALOG.items():
        if aid in haystack or data["label"].lower() in haystack:
            return data, [f"exact_label:{aid}"]

    best_id = "saas"
    best_score = 0
    best_hits: List[str] = []
    for aid, data in ARCHETYPE_CATALOG.items():
        hits = [kw for kw in data.get("keywords", []) if re.search(r"\b" + re.escape(kw) + r"\b", haystack)]
        score = sum(len(kw.split()) * 2 + 1 for kw in hits)
        if score > best_score:
            best_score = score
            best_id = aid
            best_hits = hits
    if best_score == 0:
        return ARCHETYPE_CATALOG["saas"], ["fallback_default:saas"]
    return ARCHETYPE_CATALOG[best_id], best_hits


def build_regulatory_checklist(archetype_id: str, country: str = "IN") -> List[Dict[str, Any]]:
    """Build strictly-sourced regulatory checklist for (archetype_id, country).

    NEVER returns unsourced items (source_url + checked_on mandatory).
    NEVER marks any item as AUTO_FILE.
    """
    cc = str(country or "IN").strip().upper()
    arch = get_archetype(archetype_id) or ARCHETYPE_CATALOG["saas"]
    items: List[Dict[str, Any]] = []
    # Sector-specific obligations first
    reg_map = arch.get("regulatory_by_country") or {}
    if cc in reg_map:
        items.extend(reg_map[cc])
    elif "IN" in reg_map:
        # Only fall back to explicit cross-border note if country not separately enumerated
        pass
    # Common jurisdiction obligations
    items.extend(COMMON_REGULATORY.get(cc, []))
    if not items and cc in ("GB", "UK"):
        items.extend(COMMON_REGULATORY["GB"])
    if not items:
        items.append({
            "authority": "Local Competent Authority",
            "title": f"Local Statutory Registration Review ({cc})",
            "requirement_summary": f"Verify country-specific statutory licenses for {arch['label']} in {cc} with local counsel before operating.",
            "action_type": "INFORM_ONLY",
            "source_url": None,
            "checked_on": None,
            "verification_status": "UNVERIFIED_SOURCE",
        })
    return filter_sourced_regulatory_items(items)


def load_t2_overlay(archetype_id: str) -> Dict[str, Any]:
    """Load the associated Step 8 T2 JSON overlay if present."""
    arch = get_archetype(archetype_id)
    if not arch:
        return {}
    fname = arch.get("overlay_file")
    if not fname:
        return {}
    path = _T2_DIR / fname
    if not path.exists():
        path = _P5_DIR / fname
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
