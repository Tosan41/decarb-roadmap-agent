"""
Unit tests for src/api/egrid.py — eGRID subregion lookup table.
No network calls required.
"""

import pytest
from src.impact_ppa.api.egrid import (
    EGRID_SUBREGIONS,
    STATE_TO_SUBREGION,
    get_subregion_data,
)


class TestEGridSubregions:
    REQUIRED_KEYS = {"ef", "nox", "so2", "coal", "gas", "re", "loss"}

    def test_all_subregions_have_required_keys(self):
        for code, data in EGRID_SUBREGIONS.items():
            missing = self.REQUIRED_KEYS - data.keys()
            assert not missing, f"Subregion {code} missing keys: {missing}"

    def test_emission_factors_are_positive(self):
        for code, data in EGRID_SUBREGIONS.items():
            assert data["ef"] > 0, f"Subregion {code} has non-positive emission factor"

    def test_loss_factor_is_fraction(self):
        for code, data in EGRID_SUBREGIONS.items():
            assert 0 < data["loss"] < 1, (
                f"Subregion {code} grid_loss_factor {data['loss']} is not a fraction"
            )

    def test_generation_mix_percentages_are_plausible(self):
        for code, data in EGRID_SUBREGIONS.items():
            total = data["coal"] + data["gas"] + data["re"]
            assert total <= 110, f"Subregion {code} generation mix total {total}% exceeds 110%"
            assert total >= 10, f"Subregion {code} generation mix total {total}% seems too low"

    def test_camx_cleaner_than_rfcw(self):
        assert EGRID_SUBREGIONS["CAMX"]["ef"] < EGRID_SUBREGIONS["RFCW"]["ef"]

    def test_erct_has_high_gas(self):
        assert EGRID_SUBREGIONS["ERCT"]["gas"] > 40

    def test_contains_all_26_subregions(self):
        assert len(EGRID_SUBREGIONS) == 26

    def test_rmpa_is_high_coal(self):
        # Rocky Mountains is coal-heavy
        assert EGRID_SUBREGIONS["RMPA"]["coal"] > 40


class TestStateToSubregion:
    def test_covers_all_50_states(self):
        assert len(STATE_TO_SUBREGION) == 50

    def test_texas_maps_to_erct(self):
        assert STATE_TO_SUBREGION["Texas"] == "ERCT"

    def test_california_maps_to_camx(self):
        assert STATE_TO_SUBREGION["California"] == "CAMX"

    def test_all_mapped_subregions_exist(self):
        for state, subregion in STATE_TO_SUBREGION.items():
            assert subregion in EGRID_SUBREGIONS, (
                f"State {state} maps to unknown subregion {subregion}"
            )

    @pytest.mark.parametrize("state,expected", [
        ("Texas", "ERCT"),
        ("California", "CAMX"),
        ("Ohio", "RFCW"),
        ("Georgia", "SRSE"),
        ("New York", "NYUP"),
        ("Illinois", "SRMW"),
        ("Virginia", "SRVC"),
        ("Arizona", "AZNM"),
        ("North Carolina", "SRVC"),
        ("Florida", "FRCC"),
        ("Colorado", "RMPA"),
        ("Washington", "NWPP"),
    ])
    def test_key_state_mappings(self, state, expected):
        assert STATE_TO_SUBREGION[state] == expected


class TestGetSubregionData:
    def test_returns_tuple(self):
        result = get_subregion_data("Texas")
        assert isinstance(result, tuple)
        assert len(result) == 2

    def test_returns_correct_subregion_code(self):
        code, _ = get_subregion_data("Texas")
        assert code == "ERCT"

    def test_returns_data_dict(self):
        _, data = get_subregion_data("Texas")
        assert isinstance(data, dict)
        assert "ef" in data

    def test_unknown_state_returns_default(self):
        # Should return RFCE (the fallback) without raising
        code, data = get_subregion_data("Unknown Territory")
        assert code == "RFCE"
        assert "ef" in data

    def test_california_returns_camx(self):
        code, data = get_subregion_data("California")
        assert code == "CAMX"
        assert data["ef"] == pytest.approx(0.225)
