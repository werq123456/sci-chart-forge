#!/usr/bin/env python3
"""Dynamic Output Contract Assembler & Artifact Verifier for /app/output/result.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def load_opt(path_str: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8-sig"))


def extract_contract_keys(contract: Any) -> List[str]:
    if isinstance(contract, list):
        return [str(k) for k in contract if isinstance(k, str)]
    if isinstance(contract, dict):
        if isinstance(contract.get("required"), list):
            return [str(k) for k in contract["required"]]
        if isinstance(contract.get("fields"), list):
            out = []
            for item in contract["fields"]:
                if isinstance(item, str):
                    out.append(item)
                elif isinstance(item, dict) and item.get("name"):
                    out.append(str(item["name"]))
            return out
        if isinstance(contract.get("properties"), dict):
            return [str(k) for k in contract["properties"].keys()]
        return [str(k) for k in contract.keys() if k not in ("description", "notes", "format", "type")]
    return []


def verify_files(paths: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    ok, missing = [], []
    for ps in paths:
        p = Path(ps)
        if p.exists() and p.is_file() and p.stat().st_size > 0:
            ok.append({"path": str(p), "filename": p.name, "format": p.suffix.lower().lstrip("."), "size_bytes": p.stat().st_size, "exists": True})
        else:
            missing.append(ps)
    return ok, missing


def main() -> int:
    ap = argparse.ArgumentParser(description="Assemble and verify /app/output/result.json against case output_contract.")
    ap.add_argument("--case-json", default="/input/case.json")
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--status", default="completed", choices=["completed", "partial", "blocked", "failed"])
    ap.add_argument("--summary", default="")
    ap.add_argument("--editable-source", action="append", default=[])
    ap.add_argument("--export-file", action="append", default=[])
    ap.add_argument("--spec-json", default=None)
    ap.add_argument("--lineage-json", default=None)
    ap.add_argument("--audit-json", default=None)
    ap.add_argument("--changelog-json", default=None)
    ap.add_argument("--uncertainty", action="append", default=[])
    ap.add_argument("--extra-fields", default=None)
    ap.add_argument("--strict-contract", action="store_true", help="Exit 1 if any custom output_contract key is unmatched.")
    ap.add_argument("--out", default="/app/output/result.json")
    args = ap.parse_args()

    case_data = load_opt(args.case_json) or {}
    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"

    ed_ok, ed_miss = verify_files(args.editable_source)
    ex_ok, ex_miss = verify_files(args.export_file)

    lineage = load_opt(args.lineage_json)
    audit = load_opt(args.audit_json)
    changelog = load_opt(args.changelog_json)
    extra = load_opt(args.extra_fields) or {}

    issues = []
    if not ed_ok:
        issues.append("No editable source supplied.")
    if args.audit_json and (not audit or audit.get("verdict") == "FAIL"):
        issues.append("Missing or failed chart audit.")
    if args.lineage_json and not lineage:
        issues.append("Missing source lineage.")
    if case_id == "unknown_case":
        issues.append("Missing case identity.")
    versions = (audit or {}).get("artifact_sha256", {})
    for fmt, expected in versions.items():
        candidates = [e["path"] for e in ed_ok + ex_ok if e["format"] == fmt]
        if fmt == "lineage" and lineage:
            candidates = [args.lineage_json]
        if candidates and not any(hashlib.sha256(Path(f).read_bytes()).hexdigest()==expected for f in candidates):
            issues.append(f"{fmt} differs from audited files. Rebuild or repeat the audit.")
    uncertainties: List[Any] = list(args.uncertainty)
    if audit and audit.get("warnings"):
        for w in audit["warnings"]:
            uncertainties.append({"source": "chart_audit", "note": w})
    if ed_miss or ex_miss:
        uncertainties.append({"source": "artifact_check", "note": f"Missing artifacts: editable={ed_miss}, exports={ex_miss}"})

    eff_status = args.status
    if (ed_miss or ex_miss) and eff_status == "completed":
        eff_status = "partial"

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": eff_status,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "summary": args.summary or f"Data chart deliverables generated for {case_id} ({len(ed_ok)} editable source(s), {len(ex_ok)} export(s)).",
        "editable_sources": ed_ok,
        "exports": ex_ok,
        "primary_editable_source": ed_ok[0]["path"] if ed_ok else None,
        "primary_exports": {e["format"]: e["path"] for e in ex_ok},
        "provenance_and_changes": {
            "spec_path": args.spec_json,
            "glyph_lineage_path": args.lineage_json,
            "source_files": lineage.get("source_files", {}) if lineage else {},
            "svg_lineage_injection": lineage.get("svg_lineage_injection") if lineage else None,
            "journal_preset": lineage.get("journal_preset") if lineage else None,
            "edit_changelog_path": args.changelog_json,
            "edit_summary": {
                "operations_applied": changelog.get("operations_applied"),
                "preservation_stats": changelog.get("preservation_stats"),
            }
            if changelog
            else None,
        },
        "six_checkpoint_audit": {
            "report_path": args.audit_json,
            "verdict": audit.get("verdict") if audit else None,
            "checkpoints": audit.get("checkpoints") if audit else None,
        }
        if audit
        else None,
        "uncertainties": uncertainties,
    }

    for k, v in extra.items():
        result[k] = v

    contract_keys = extract_contract_keys(case_data.get("output_contract"))
    aliases = {
        "svg": result["primary_editable_source"],
        "figure_svg": result["primary_editable_source"],
        "chart_svg": result["primary_editable_source"],
        "editable_source": result["primary_editable_source"],
        "editable_file": result["primary_editable_source"],
        "editable_files": [e["path"] for e in ed_ok],
        "pdf": result["primary_exports"].get("pdf"),
        "figure_pdf": result["primary_exports"].get("pdf"),
        "png": result["primary_exports"].get("png"),
        "figure_png": result["primary_exports"].get("png"),
        "export_files": [e["path"] for e in ex_ok],
        "exported_artifacts": ex_ok,
        "rendered_previews": [e["path"] for e in ex_ok if e["format"] == "png"],
        "artifacts": ed_ok + ex_ok,
        "sources": result["provenance_and_changes"]["source_files"],
        "provenance": result["provenance_and_changes"],
        "lineage": result["provenance_and_changes"].get("glyph_lineage_path"),
        "glyph_lineage": result["provenance_and_changes"].get("glyph_lineage_path"),
        "data_mapping": result["provenance_and_changes"].get("glyph_lineage_path"),
        "export_check": result["six_checkpoint_audit"],
        "export_checks": result["six_checkpoint_audit"],
        "audit_report": result["six_checkpoint_audit"],
        "render_report": result["six_checkpoint_audit"],
        "change_record": result["provenance_and_changes"].get("edit_summary") or [],
        "change_records": result["provenance_and_changes"].get("edit_summary") or [],
        "edits": result["provenance_and_changes"].get("edit_summary") or [],
        "uncertainty": uncertainties,
        "limitations": uncertainties,
    }
    missing_keys = []
    for ck in contract_keys:
        if ck not in result:
            if ck in aliases:
                result[ck] = aliases[ck]
            else:
                missing_keys.append(ck)

    for key in contract_keys:
        if key in result and (result[key] is None or result[key] == ""):
            missing_keys.append(key)
    if (issues or missing_keys) and result["status"] == "completed":
        result["status"] = "partial"
    result["contract_check"] = {
        "verification_errors": issues,
        "declared_contract_keys": contract_keys,
        "missing_contract_keys": missing_keys,
        "missing_artifacts": ed_miss + ex_miss,
        "all_verified": (not issues) and (not missing_keys) and (not ed_miss) and (not ex_miss),
    }

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "out": str(out_p), "case_id": case_id, "contract_check": result["contract_check"]}, ensure_ascii=False, indent=2))
    if ed_miss:
        return 1
    if args.strict_contract and (issues or missing_keys or ex_miss):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
