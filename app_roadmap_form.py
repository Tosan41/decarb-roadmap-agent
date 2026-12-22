"""
The Roadmap form without its widgets: display maps, default inputs, and the portfolio built
from the form's state. The Roadmap page and the worked examples (app_workspace_ui.py) both use
``portfolio_from_state``, so an example gives the figures a user gets by typing the same inputs.
"""

from __future__ import annotations

import app_budget_ui
import app_de_ui as de_ui
import app_eu_ui
import app_finance_ui
from app_de_ui import DE_DEFAULTS
from app_eu_ui import EU_DEFAULTS
from cli_decarb import _CZ_MAP, _TYPE_MAP, _parse_cz, _parse_type
from src.models import BudgetTier, BuildingProfile, Locale, PortfolioInput, SBTiCategory
from src.portfolio_csv import _STATES as _US_STATES_NORM


class FormError(ValueError):
    """An input is missing; the message is for the user."""


# Building type: "office" → "Office", etc.
TYPE_DISPLAY   = [v.value for v in _TYPE_MAP.values()]
TYPE_KEY_OF    = {v.value: k for k, v in _TYPE_MAP.items()}

# Climate zone: "4a" → "4A — Mixed, humid", etc.
CZ_DISPLAY     = [v.value for v in _CZ_MAP.values()]
CZ_KEY_OF      = {v.value: k for k, v in _CZ_MAP.items()}

# Budget tiers for Step 2
# Measure scope: which ECM cost tiers the technical roadmap considers (ecm_database
# BUDGET_COST_TIERS). Not a budget — the gross capital budget is a separate input that
# drives the Funded Package (src/budget.py) and never changes the roadmap.
BUDGET_LABELS = [
    "Low-cost measures only",
    "Low + medium-cost measures (default)",
    "Up to high-cost measures",
    "All measures (deep retrofit)",
]
BUDGET_TO_TIER = dict(zip(BUDGET_LABELS, [BudgetTier.LOW_COST, BudgetTier.MODERATE,
                                            BudgetTier.AGGRESSIVE, BudgetTier.DEEP_RETROFIT]))

# Equipment field → model value conversions
HVAC_MAP = {
    "Don't know":            None,
    "Chiller + boiler":      "chiller",
    "Rooftop units (RTU)":   "RTU",
    "Heat pump (air-source)":"heat pump",
    "Heat pump (ground-source)": "heat pump",
    "VRF system":            "VRF",
    "Fan coil units":        "other",
    "Other / mixed":         "other",
}
LIGHTING_MAP = {
    "Don't know":                       None,
    "Mostly fluorescent (T8/T12)":      "fluorescent",
    "Mixed (some LED, some fluorescent)":"mixed",
    "Mostly LED":                        "LED",
    "HID / high-bay":                    "HID",
}
BAS_TO_BOOL = {
    "Don't know":                          False,
    "No BAS":                              False,
    "Basic BAS (scheduling only)":         True,
    "Advanced BAS (scheduling + monitoring)": True,
    "Advanced BAS with FDD (fault detection)": True,
}

DEFAULTS: dict = {
    # Navigation
    "step":             0,
    "locale":           Locale.US.value,
    "show_help":        False,
    "roadmap":          None,
    "csv_buildings":    None,
    # Persisted so Step 2's "Analyze" knows a CSV was uploaded on Step 1
    "input_mode":       "Manual entry — single building",
    "_last_zip":        "",
    # Step 1 — building identity (matches widget keys + defaults)
    "bld_name":         "HQ Office",
    "bld_type_display": "Office",
    "bld_state":        "Pennsylvania",
    "bld_city":         "Philadelphia",
    "bld_zip":          "19103",
    "bld_cz_display":   "4A — Mixed, humid",
    "bld_area":         150_000,
    "bld_year":         1985,
    # Step 1 — energy data
    "bld_elec_kwh":     2_400_000,
    "bld_gas_therms":   45_000,
    "bld_elec_rate":    0.12,
    "bld_gas_rate":     1.15,
    "bld_peak_kw":      650,
    "bld_demand_chg":   18.0,
    # Step 1 — equipment
    "bld_hvac_type":    "Chiller + boiler",
    "bld_hvac_age":     22,
    "bld_lighting":     "Mixed (some LED, some fluorescent)",
    "bld_bas":          "Basic BAS (scheduling only)",
    "bld_pond":         False,
    # Step 2 — targets & budget
    "tgt_pct":          50,
    "tgt_base":         2024,
    "tgt_year":         2035,
    "tgt_budget":       "Low + medium-cost measures (default)",
    "us_budget_mode":   "none",
    "us_capital_budget": None,
    "us_budget_phases": "Phase 1 only (near-term, default)",
    "tgt_re":           "Yes — solar PV, battery storage, and RE procurement",
    "tgt_elec":         "Yes — heat pumps (ASHP, GSHP, HPWH)",
    "tgt_discount":     6.0,
    "sbti_cat":         "Category A",
    "sbti_nz":          2050,
    "sbti_s3":          0,
}
DEFAULTS.update(DE_DEFAULTS)
DEFAULTS.update(EU_DEFAULTS)
DEFAULTS.update(app_finance_ui.FINANCE_DEFAULTS)


def portfolio_from_state(S) -> PortfolioInput:
    """The analysis inputs from the form's state. Raises FormError or ValueError."""
    _is_de = S.get("locale") == Locale.DE.value
    _eu_screen = _is_de and app_eu_ui.is_screening_single(S, de_ui.is_portfolio_mode(S))
    _budget_label = S.get("tgt_budget", BUDGET_LABELS[1])
    _budget_tier  = BUDGET_TO_TIER.get(_budget_label, BudgetTier.MODERATE)
    _discount     = float(S.get("tgt_discount", 6.0)) / 100.0
    _include_re   = S.get("tgt_re", "Yes").startswith("Yes")
    _include_elec = S.get("tgt_elec", "Yes").startswith("Yes")

    _portfolio_mode_s2 = S.get("input_mode", "Manual entry").startswith("Portfolio")
    if _is_de:
        _budget_tier = de_ui.BUDGET_TIER_DE.get(S.get("tgt_budget"), BudgetTier.MODERATE)

    if _is_de and de_ui.is_portfolio_mode(S):
        _buildings = list(S.get("de_csv_buildings") or [])
        if not _buildings:
            raise FormError("No German portfolio loaded. Go back to Step 1 and upload your CSV.")
        for _b in _buildings:
            _b.budget_tier = _budget_tier
        _client = S.get("de_client", "").strip() or "German portfolio"
    elif _eu_screen:
        _buildings = [app_eu_ui.build_screening_building(S, _budget_tier)]
        _client    = _buildings[0].name
    elif _is_de:
        _buildings = [de_ui.build_german_building(S, _budget_tier)]
        _client    = _buildings[0].name
    elif _portfolio_mode_s2:
        _buildings = S.get("csv_buildings") or []
        if not _buildings:
            raise FormError("No portfolio CSV loaded. Go back to Step 1 and upload your CSV.")
        for _b in _buildings:
            _b.budget_tier = _budget_tier
        _client = "Portfolio"
    else:
        _cz_disp = S.get("bld_cz_display", CZ_DISPLAY[6])
        _cz_key  = CZ_KEY_OF.get(_cz_disp, "4a")
        _type_disp = S.get("bld_type_display", "Office")
        _type_key  = TYPE_KEY_OF.get(_type_disp, "office")
        _peak_kw = float(S.get("bld_peak_kw", 0))

        _bld = BuildingProfile(
            name             = S.get("bld_name", "Building 1"),
            building_type    = _parse_type(_type_key),
            climate_zone     = _parse_cz(_cz_key),
            state            = _US_STATES_NORM.get(S.get("bld_state", "").strip().lower(),
                                                   S.get("bld_state", "Pennsylvania")),
            city             = S.get("bld_city", ""),
            zip_code         = S.get("bld_zip", "00000"),
            gross_area_sf    = float(S.get("bld_area", 50_000)),
            year_built       = int(S.get("bld_year", 1990)),
            electricity_kwh  = float(S.get("bld_elec_kwh", 0)),
            natural_gas_therms = float(S.get("bld_gas_therms", 0)),
            electricity_rate = float(S.get("bld_elec_rate", 0.12)),
            gas_rate         = float(S.get("bld_gas_rate", 1.10)),
            peak_demand_kw   = _peak_kw if _peak_kw > 0 else None,
            demand_charge    = float(S.get("bld_demand_chg", 0)),
            hvac_type        = HVAC_MAP.get(S.get("bld_hvac_type", "Don't know")),
            hvac_age_years   = int(S.get("bld_hvac_age", 0)) or None,
            lighting_type    = LIGHTING_MAP.get(S.get("bld_lighting", "Don't know")),
            has_bms          = BAS_TO_BOOL.get(S.get("bld_bas", "Don't know"), False),
            has_solar_pond   = bool(S.get("bld_pond", False)),
            budget_tier      = _budget_tier,
        )
        _buildings = [_bld]
        _client    = S.get("bld_name", "Building 1")

    return PortfolioInput(
        client_name          = _client,
        buildings            = _buildings,
        target_reduction_pct = float(S.get("tgt_pct", 50)),
        target_year          = int(S.get("tgt_year", 2035)),
        base_year            = int(S.get("tgt_base", 2024)),
        discount_rate        = _discount,
        include_renewables   = _include_re,
        include_electrification = _include_elec,
        sbti_category        = (SBTiCategory.CATEGORY_A
                                if S.get("sbti_cat") == "Category A"
                                else SBTiCategory.CATEGORY_B),
        sbti_net_zero_year   = int(S.get("sbti_nz", 2050)),
        scope3_footprint_tons= float(S.get("sbti_s3", 0)),
        locale               = Locale.DE if _is_de else Locale.US,
        co2_price_escalation_eur = float(S.get("de_co2_esc", 10.0)),
        carbon_cost_enabled  = bool(S.get("de_carbon_on", True)) if _is_de else True,
        internal_carbon      = app_finance_ui.internal_carbon_from_state(S, _is_de),
        federal_solar        = None if _is_de else app_finance_ui.federal_solar_from_state(S),
        capital_budget       = app_budget_ui.capital_budget_from_state(S, _is_de),
        budget_phases        = app_budget_ui.BUDGET_PHASES_OF.get(
            S.get("de_budget_phases" if _is_de else "us_budget_phases"), 1),
        default_country      = (app_eu_ui.default_country_code(S)
                                if _is_de and de_ui.is_portfolio_mode(S) else None),
        fx_rates             = app_eu_ui.fx_rates_from_state(S) if _eu_screen else [],
    )
