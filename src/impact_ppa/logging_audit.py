"""
Structured logging and audit trail for the Impact PPA agent.

Every analysis run appends a JSON record to data/audit/audit_log.jsonl.
The record captures: timestamp, project name/location, scores, NPV, flags,
API call outcomes, and any warnings raised during the run.
"""

import json
import logging
import os
import traceback
from datetime import datetime, timezone
from typing import Optional

from src.impact_ppa.models import ImpactAnalysis

# ---------------------------------------------------------------------------
# Module-level logger (writes to stdout + rotating file)
# ---------------------------------------------------------------------------

_LOG_DIR  = os.path.join(os.path.dirname(__file__), "..", "..", "data", "impact_ppa", "logs")
_AUDIT_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data", "impact_ppa", "audit")

os.makedirs(_LOG_DIR,   exist_ok=True)
os.makedirs(_AUDIT_DIR, exist_ok=True)

_LOG_PATH   = os.path.join(_LOG_DIR,   "impact_ppa.log")
_AUDIT_PATH = os.path.join(_AUDIT_DIR, "audit_log.jsonl")


def _build_logger() -> logging.Logger:
    logger = logging.getLogger("impact_ppa")
    if logger.handlers:          # avoid adding handlers twice in tests
        return logger
    logger.setLevel(logging.DEBUG)

    fmt = logging.Formatter(
        "[%(asctime)s] %(levelname)-8s %(name)s — %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler (INFO+)
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # File handler (DEBUG+)
    try:
        fh = logging.FileHandler(_LOG_PATH, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except OSError:
        pass  # non-fatal if log dir isn't writable

    return logger


logger = _build_logger()


# ---------------------------------------------------------------------------
# Audit trail helpers
# ---------------------------------------------------------------------------

def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def log_run_start(project_name: str, lat: float, lng: float, state: str) -> str:
    """
    Log the start of an analysis run. Returns a run_id (ISO timestamp string)
    that should be passed to log_run_complete / log_run_error.
    """
    run_id = _iso_now()
    logger.info(
        "Analysis started | project=%r  state=%s  lat=%.4f  lng=%.4f",
        project_name, state, lat, lng,
    )
    return run_id


def log_api_call(api: str, status: str, cached: bool, detail: str = "") -> None:
    """Log the outcome of a single API call."""
    logger.debug(
        "API call | api=%-12s  status=%-7s  cached=%s  %s",
        api, status, cached, detail,
    )


def log_run_complete(
    run_id: str,
    result: ImpactAnalysis,
    output_files: Optional[list] = None,
    weights: Optional[dict] = None,
) -> None:
    """
    Append a complete audit record to audit_log.jsonl and emit summary log lines.
    """
    p = result.project
    record = {
        "run_id": run_id,
        "completed_at": _iso_now(),
        "project": {
            "name": p.name,
            "state": p.state,
            "county": p.county,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "capacity_mw": p.capacity_mw,
            "technology": p.technology.value,
            "offtake": p.offtake_structure.value,
            "contract_term_years": p.contract_term_years,
        },
        "scores": {
            "composite": round(result.composite_score, 2),
            "public_health":        round(result.public_health.score, 2),
            "economic_development": round(result.economic_development.score, 2),
            "ecosystem_services":   round(result.ecosystem_services.score, 2),
            "community_benefits":   round(result.community_benefits.score, 2),
            "grid_reliability":     round(result.grid_reliability.score, 2),
        },
        "financials": {
            "grand_unified_npv": round(result.grand_unified_npv, 2),
            "annual_health_value": round(
                result.public_health.key_metrics.get("annual_health_value", 0), 2
            ),
        },
        "flags": {
            "ej_community": result.ej_community_flag,
            "ira_energy_community": result.ira_energy_community,
            "engagement_priority": result.engagement_priority,
        },
        "weights_applied": weights or result.dimension_weights,
        "output_files": output_files or [],
    }

    logger.info(
        "Analysis complete | score=%.1f  npv=$%s  priority=%s  ej=%s  ira=%s",
        result.composite_score,
        f"{result.grand_unified_npv:,.0f}",
        result.engagement_priority.upper(),
        "YES" if result.ej_community_flag else "no",
        "YES" if result.ira_energy_community else "no",
    )

    try:
        with open(_AUDIT_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        logger.debug("Audit record written to %s", _AUDIT_PATH)
    except OSError as exc:
        logger.warning("Could not write audit record: %s", exc)


def log_run_error(run_id: str, project_name: str, exc: Exception) -> None:
    """Log a failed analysis run."""
    record = {
        "run_id": run_id,
        "failed_at": _iso_now(),
        "project_name": project_name,
        "error_type": type(exc).__name__,
        "error_message": str(exc),
        "traceback": traceback.format_exc(),
    }
    logger.error(
        "Analysis FAILED | project=%r  error=%s: %s",
        project_name, type(exc).__name__, exc,
    )
    try:
        with open(_AUDIT_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Convenience: read audit log
# ---------------------------------------------------------------------------

def read_audit_log(n: int = 50) -> list:
    """Return the last n records from the audit log (newest first)."""
    if not os.path.exists(_AUDIT_PATH):
        return []
    with open(_AUDIT_PATH, encoding="utf-8") as fh:
        lines = fh.readlines()
    records = []
    for line in reversed(lines):
        line = line.strip()
        if line:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        if len(records) >= n:
            break
    return records
