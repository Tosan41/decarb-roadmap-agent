"""Bundled client profiles: descriptions shown in the UI must match the profile data."""

import json
import os
import re

import pytest

from src.impact_ppa.profiles import PROFILES_DIR, create_profile, list_profiles, load_profile

_PROFILES = sorted(f for f in os.listdir(PROFILES_DIR) if f.endswith(".json"))
_DIM_WORDS = {
    "public_health": "public health", "economic_development": "economic development",
    "ecosystem_services": "ecosystem", "community_benefits": "community benefits",
    "grid_reliability": "grid & reliability",
}


@pytest.mark.parametrize("filename", _PROFILES)
def test_profile_has_a_short_description(filename):
    p = load_profile(os.path.join(PROFILES_DIR, filename))
    d = p.get("description", "")
    assert d.strip(), f"{filename} has no description"
    assert 1 <= len(re.findall(r"[.!?](\s|$)", d)) <= 2, f"{filename}: description should be 1-2 sentences"


@pytest.mark.parametrize("filename", _PROFILES)
def test_description_percentages_match_weights(filename):
    """'community benefits highest (40%)' must be the profile's real weight."""
    p = load_profile(os.path.join(PROFILES_DIR, filename))
    w = p["dimension_weights"]
    d = p["description"].lower()
    for dim, word in _DIM_WORDS.items():
        m = re.search(re.escape(word) + r"[^0-9%]{0,25}?(\d+)%", d)
        if m:
            assert int(m.group(1)) == round(w[dim] * 100), f"{filename}: {word} {m.group(1)}% vs {w[dim]:.0%}"
    if "equally" in d:
        assert len(set(w.values())) == 1


def test_enterprise_tech_buyer_profile_replaces_the_old_name():
    names = {p["filename"]: p["client_name"] for p in list_profiles()}
    assert names["enterprise_tech_buyer.json"] == "Enterprise Tech Buyer"
    for f in _PROFILES:
        with open(os.path.join(PROFILES_DIR, f), encoding="utf-8") as fh:
            assert "microsoft" not in fh.read().lower()


def test_enterprise_tech_buyer_weights_unchanged():
    p = load_profile(os.path.join(PROFILES_DIR, "enterprise_tech_buyer.json"))
    assert p["dimension_weights"] == {
        "public_health": 0.15, "economic_development": 0.15, "ecosystem_services": 0.10,
        "community_benefits": 0.40, "grid_reliability": 0.20,
    }
    assert p["enable_enterprise_tech_buyer_overlay"] is True
    assert p["thresholds"] == {"min_composite_score": 60, "require_ej_screening": True,
                               "ej_flag_percentile": 80, "max_engagement_priority": "enhanced"}


def test_list_profiles_returns_descriptions():
    assert all(p["description"] for p in list_profiles())


def test_create_profile_accepts_description(tmp_path):
    path = create_profile("Test Buyer", {k: 0.2 for k in _DIM_WORDS},
                          output_path=str(tmp_path / "t.json"), description="A test buyer.")
    with open(path, encoding="utf-8") as fh:
        assert json.load(fh)["description"] == "A test buyer."
