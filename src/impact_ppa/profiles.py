"""
Client profile loader, validator, and manager (Section 14).

Profiles are JSON files in client_profiles/ that store per-client
dimension weights, overlay preferences, thresholds, and output settings.
"""

import json
import os
from typing import Optional

PROFILES_DIR = os.path.join(os.path.dirname(__file__), "client_profiles")

_REQUIRED_WEIGHT_KEYS = {
    "public_health", "economic_development", "ecosystem_services",
    "community_benefits", "grid_reliability",
}

_DEFAULT_PROFILE = {
    "client_name": "Default",
    "description": "",
    "contact": "",
    "dimension_weights": {
        "public_health": 0.20,
        "economic_development": 0.20,
        "ecosystem_services": 0.20,
        "community_benefits": 0.20,
        "grid_reliability": 0.20,
    },
    "enable_enterprise_tech_buyer_overlay": False,
    "thresholds": {
        "min_composite_score": 50,
        "require_ej_screening": False,
        "ej_flag_percentile": 80,
        "max_engagement_priority": "standard",
    },
    "output_preferences": {
        "include_ej_report": False,
        "include_stakeholder_map": False,
        "include_client_branding": False,
        "pdf_footer": "Prepared by Impact PPA Co-Benefits Agent",
    },
    "notes": "",
}


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------

def validate_profile(profile: dict) -> None:
    """
    Validate a profile dict.  Raises ValueError if weights are missing or
    don't sum to 1.0 (±0.01).
    """
    weights = profile.get("dimension_weights", {})
    missing = _REQUIRED_WEIGHT_KEYS - set(weights.keys())
    if missing:
        raise ValueError(f"Profile is missing dimension weight keys: {missing}")

    total = sum(weights.values())
    if abs(total - 1.0) > 0.01:
        raise ValueError(
            f"Dimension weights must sum to 1.0, got {total:.4f}.  "
            f"Weights: {weights}"
        )


def load_profile(profile_path: str) -> dict:
    """Load and validate a client profile from a JSON file."""
    with open(profile_path, encoding="utf-8") as fh:
        profile = json.load(fh)
    validate_profile(profile)
    return profile


def list_profiles() -> list:
    """
    Return a list of {filename, path, client_name, description} dicts for every
    .json file found in client_profiles/.
    """
    profiles = []
    if not os.path.isdir(PROFILES_DIR):
        return profiles
    for filename in sorted(os.listdir(PROFILES_DIR)):
        if not filename.endswith(".json"):
            continue
        path = os.path.join(PROFILES_DIR, filename)
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            profiles.append({
                "filename": filename,
                "path": path,
                "client_name": data.get("client_name", filename),
                "description": data.get("description", ""),
            })
        except (OSError, json.JSONDecodeError):
            pass
    return profiles


def create_profile(
    client_name: str,
    weights: dict,
    output_path: Optional[str] = None,
    **kwargs,
) -> str:
    """
    Create a new client profile JSON and write it to disk.

    Extra kwargs accepted:
        description, contact, enterprise_tech_buyer_overlay, min_score, ej_screening,
        ej_percentile, engagement, ej_report, stakeholder_map, footer, notes
    """
    profile = {
        "client_name": client_name,
        "description": kwargs.get("description", ""),
        "contact": kwargs.get("contact", ""),
        "dimension_weights": weights,
        "enable_enterprise_tech_buyer_overlay": kwargs.get("enterprise_tech_buyer_overlay", False),
        "thresholds": {
            "min_composite_score": kwargs.get("min_score", 50),
            "require_ej_screening": kwargs.get("ej_screening", False),
            "ej_flag_percentile": kwargs.get("ej_percentile", 80),
            "max_engagement_priority": kwargs.get("engagement", "standard"),
        },
        "output_preferences": {
            "include_ej_report": kwargs.get("ej_report", False),
            "include_stakeholder_map": kwargs.get("stakeholder_map", False),
            "include_client_branding": False,
            "pdf_footer": kwargs.get("footer", "Prepared by Impact PPA Co-Benefits Agent"),
        },
        "notes": kwargs.get("notes", ""),
    }
    validate_profile(profile)

    if not output_path:
        slug = client_name.lower().replace(" ", "_")
        os.makedirs(PROFILES_DIR, exist_ok=True)
        output_path = os.path.join(PROFILES_DIR, f"{slug}.json")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(profile, fh, indent=4)

    return output_path


def get_weights(profile: Optional[dict]) -> Optional[dict]:
    """Extract dimension_weights from a loaded profile, or None if no profile."""
    if profile is None:
        return None
    return profile.get("dimension_weights")
