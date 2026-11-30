"""
Streamlit UI for the EU-Germany locale: building form, Wärmeplan check,
baseline benchmark, and the GEG/Wärmeplan results panel.

Imported by app_decarb.py; widget keys are prefixed "de_" and seeded from
DE_DEFAULTS through the app's session-state defaults.
"""

from __future__ import annotations

from html import escape

import streamlit as st

from src.de.climate import plz_to_din_zone, zone_label
from src.de.constants import (
    BUILDING_TYPE_DE, DEFAULT_RATES_EUR, EPC_BANDS, EPC_NONRESIDENTIAL_NOTE,
)
from src.de.models import AutomationClass, GermanBuilding, HeatingSystem, WaermeplanPathway
from src.de.portfolio_csv import OPTIONAL, REQUIRED, parse_german_portfolio_csv
from src.de.regulatory import NO_PV_EXPLAINER, epc_after_lines
from src.de.waermeplan import check_waermeplan

import os
from src.models import BudgetTier, BuildingType

ZONE_LABELS = [zone_label(z) for z in range(1, 16)]
TYPE_LABELS = [f"{bt.value} — {BUILDING_TYPE_DE[bt]}" if bt in BUILDING_TYPE_DE else bt.value
               for bt in BuildingType]
_TYPE_OF = dict(zip(TYPE_LABELS, BuildingType))
HEATING_LABELS = [h.value for h in HeatingSystem]
PATHWAY_LABELS = [p.value for p in WaermeplanPathway]
AUTOMATION_LABELS = [a.value for a in AutomationClass]
VENT_LABELS = ["None (window ventilation)", "Mechanical, no heat recovery",
               "Mechanical with heat recovery"]
WINDOW_LABELS = {"Single glazing": "single", "Double glazing": "double", "Triple glazing": "triple"}
POP_LABELS = {"Over 100,000 inhabitants": "over_100k", "Up to 100,000 inhabitants": "up_to_100k"}

BUDGET_LABELS_DE = [
    "Low cost only (under €50K)",
    "Moderate investment (€50K–€250K)",
    "Aggressive investment (€250K–€1M)",
    "No budget constraint",
]
BUDGET_TIER_DE = dict(zip(BUDGET_LABELS_DE, [BudgetTier.LOW_COST, BudgetTier.MODERATE,
                                             BudgetTier.AGGRESSIVE, BudgetTier.DEEP_RETROFIT]))
BUDGET_AMOUNTS_DE = {BudgetTier.LOW_COST: 50_000, BudgetTier.MODERATE: 150_000,
                     BudgetTier.AGGRESSIVE: 750_000, BudgetTier.DEEP_RETROFIT: float("inf")}

# Spec §6 sample building — 1,500 m² office in Munich, built 1985
DE_DEFAULTS: dict = {
    "de_name":        "Bürogebäude München",
    "de_type":        TYPE_LABELS[0],
    "de_plz":         "80331",
    "de_city":        "München",
    "de_zone":        zone_label(13),
    "_last_plz":      "",
    "de_area":        1_500,
    "de_floors":      3,
    "de_year":        1985,
    "de_elec_kwh":    60_000,
    "de_elec_rate":   DEFAULT_RATES_EUR["electricity"],
    "de_heat":        HeatingSystem.GAS_BOILER.value,
    "de_fuel_kwh":    165_000,
    "de_fuel_rate":   DEFAULT_RATES_EUR["natural_gas"],
    "de_dh_rate":     DEFAULT_RATES_EUR["district_heating"],
    "de_dh_ef":       0.150,
    "de_dh_avail":    False,
    "de_flow_temp":   70,
    "de_boiler_age":  25,
    "de_units":       None,
    "de_hydraulic":   False,
    "de_facade":      False,
    "de_windows":     "Double glazing",
    "de_roof":        False,
    "de_basement":    True,
    "de_vent":        VENT_LABELS[0],
    "de_cooling":     False,
    "de_cooling_age": 15,
    "de_led":         False,
    "de_automation":  AutomationClass.D.value,
    "de_pv":          False,
    "de_solar":       False,
    "de_isfp":        False,
    "de_owner":       False,
    "de_income":      False,
    "de_hp_eff":      True,
    "de_pop":         list(POP_LABELS)[0],
    "de_pathway":     WaermeplanPathway.UNKNOWN.value,
    "de_co2_esc":     10.0,
    "de_capital_budget": None,
    "de_budget_phases":  "Phase 1 only (near-term, default)",
    "de_input_mode":  "Manual entry — single building",
    "de_client":      "German portfolio",
    "de_csv_buildings": None,
}

INPUT_MODES = ["Manual entry — single building", "Portfolio CSV — multiple buildings"]
TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "examples", "sample_portfolio_de.csv")


def is_portfolio_mode(S) -> bool:
    return S.get("de_input_mode", INPUT_MODES[0]) == INPUT_MODES[1]


def render_portfolio_upload(S, tip, fh) -> None:
    """Portfolio CSV mode: template, column guide, upload with per-row error report."""
    tip(
        "<b>Portfolio CSV:</b> one row per building. The PLZ sets each building's DIN climate "
        "zone and Wärmeplan check. German Excel exports work as-is — semicolons, decimal commas "
        "(0,28) and umlauts are handled. Add a <code>waermeplan</code> column with each "
        "municipality's designated pathway where you know it."
    )
    st.text_input("Portfolio / client name", key="de_client")
    if os.path.exists(TEMPLATE_PATH):
        with open(TEMPLATE_PATH, "rb") as f:
            st.download_button("⬇ Download German portfolio template (CSV)", f.read(),
                               file_name="veridis_portfolio_template_de.csv", mime="text/csv")
    st.markdown(
        '<div class="vrd-col-note"><b>Required:</b> '
        + ", ".join(f"<code>{c}</code>" for c in REQUIRED)
        + ", and <code>heating_kwh</code> unless the system is a heat pump.<br>"
        "<b>Values:</b> <code>heating_system</code> = gas_boiler · gas_condensing · oil · lpg · "
        "pellets · district_heating · heat_pump (German terms such as Fernwärme also work); "
        "<code>waermeplan</code> = heat_pump · district_heating · hydrogen · unknown; "
        "<code>population</code> = over_100k · up_to_100k (only needed outside the bundled city "
        "table); yes/no columns accept ja/nein.<br><b>Optional:</b> "
        + ", ".join(f"<code>{c}</code>" for c in OPTIONAL if c != "heating_kwh")
        + "</div>",
        unsafe_allow_html=True,
    )

    up = st.file_uploader("Upload German portfolio CSV", type="csv", key="de_portfolio_file",
                          label_visibility="collapsed")
    if up is not None:
        res = parse_german_portfolio_csv(up.getvalue())
        if res.errors:
            S["de_csv_buildings"] = None
            st.error(f"{len(res.errors)} problem(s) in {up.name} — fix them and re-upload. "
                     "Nothing was imported.")
            st.markdown(
                '<div class="vrd-gap-close">'
                + "<br>".join(escape(str(e)) for e in res.errors[:40])
                + (f"<br>… and {len(res.errors) - 40} more" if len(res.errors) > 40 else "")
                + "</div>",
                unsafe_allow_html=True,
            )
            return
        S["de_csv_buildings"] = res.buildings
        fmt = "German format (semicolon, decimal comma)" if res.decimal_comma else "comma-separated"
        st.success(f"✓ Loaded {len(res.buildings)} building(s) from {up.name} · {fmt}")
        for w in res.warnings:
            st.warning(w)
    if S.get("de_csv_buildings"):
        st.dataframe(preview_rows(S["de_csv_buildings"]), width="stretch", hide_index=True)


def preview_rows(buildings) -> list[dict]:
    rows = []
    for b in buildings:
        wp = check_waermeplan(b.plz, b.municipality_population_class)
        rows.append({
            "Building": b.name,
            "Type": BUILDING_TYPE_DE.get(b.building_type, b.building_type.value),
            "PLZ": b.plz,
            "DIN zone": b.din_zone,
            "Area": f"{b.area_m2:,.0f} m²",
            "Heating": b.heating_system.value.split(" (")[0],
            "Heat kWh": f"{b.heating_fuel_kwh:,.0f}",
            "Elec kWh": f"{b.electricity_kwh:,.0f}",
            "Wärmeplan pathway": b.waermeplan_pathway.value,
            "Heat plan due": (f"{wp.deadline:%d %b %Y}" if wp.deadline else "set population"),
        })
    return rows


def portfolio_baseline_rows(rm, money) -> list[dict]:
    rows = []
    for b, n, d in zip(rm.portfolio.buildings, rm.normalized_buildings,
                       rm.locale_details["buildings"]):
        rows.append({
            "Building": b.name,
            "EPC": n.epc_class + (" *" if n.epc_benchmark_only else ""),
            "After (with PV credit)": d["epc_after"],
            "After (without PV credit)": d["epc_after_no_pv"],
            "Final kWh/m²": round(n.final_eui_kwh_m2),
            "Primary kWh/m²": round(n.primary_eui_kwh_m2),
            "tCO₂e": round(n.total_co2_tons, 1),
            "Scope 1 t": round(n.scope1_tons, 1),
            "Scope 2 t": round(n.scope2_tons, 1),
            "Energy cost": money(n.total_energy_cost),
            "MEPS": "2030" if n.epc_class in ("G", "H") else "2033" if n.epc_class == "F" else "—",
        })
    return rows


def render_building_form(S, section, fh) -> None:
    """Step 1 form for a German building. section/fh are the app's layout helpers."""
    c1, c2 = st.columns(2)
    with c1:
        st.text_input("Building name *", key="de_name")
        st.selectbox("Building type *", TYPE_LABELS, key="de_type")
        st.text_input("City", key="de_city")
    with c2:
        st.text_input("Postleitzahl (PLZ) *", key="de_plz", max_chars=5)
        plz = S.get("de_plz", "").strip()
        if plz != S.get("_last_plz"):
            S["_last_plz"] = plz
            try:
                S["de_zone"] = zone_label(plz_to_din_zone(plz)[0])
            except ValueError:
                pass
        st.selectbox("DIN V 18599 climate zone", ZONE_LABELS, key="de_zone")
        try:
            exact = plz_to_din_zone(plz)[1]
            fh("Auto-filled from the PLZ" + ("." if exact else
               " by postal region (approximate) — override for mountain or valley sites."))
        except ValueError:
            fh("Enter a 5-digit PLZ to auto-fill the climate zone.")

    c3, c4, c5 = st.columns(3)
    with c3:
        st.number_input("Net floor area (m²) *", min_value=50, max_value=500_000, step=50, key="de_area")
    with c4:
        st.number_input("Storeys", min_value=1, max_value=60, step=1, key="de_floors")
    with c5:
        st.number_input("Year built", min_value=1850, max_value=2026, step=1, key="de_year")

    section("Annual energy (final energy, kWh)")
    e1, e2 = st.columns(2)
    with e1:
        st.number_input("Electricity (kWh/yr) *", min_value=0, step=1_000, key="de_elec_kwh")
        st.selectbox("Heating system *", HEATING_LABELS, key="de_heat")
        heat = HeatingSystem(S["de_heat"])
        if heat != HeatingSystem.HEAT_PUMP:
            st.number_input("Heating fuel / district heat (kWh/yr) *", min_value=0, step=1_000,
                            key="de_fuel_kwh")
            fh("Space heating + hot water. For gas, use the kWh on the bill (Brennwert).")
        else:
            fh("Heat pump electricity is included in the electricity figure above.")
    with e2:
        st.number_input("Electricity price (€/kWh)", min_value=0.05, max_value=1.0, step=0.01,
                        format="%.3f", key="de_elec_rate")
        if heat not in (HeatingSystem.HEAT_PUMP, HeatingSystem.DISTRICT_HEATING):
            st.number_input("Fuel price (€/kWh, excl. CO₂ levy)", min_value=0.01, max_value=0.5,
                            step=0.005, format="%.3f", key="de_fuel_rate")
            fh("The BEHG CO₂ levy (€55/t in 2026, ≈1.1 ct/kWh on gas) is added by the model.")
    if heat == HeatingSystem.DISTRICT_HEATING or S.get("de_dh_avail"):
        d1, d2 = st.columns(2)
        with d1:
            st.number_input("District heating price (€/kWh)", min_value=0.02, max_value=0.5,
                            step=0.005, format="%.3f", key="de_dh_rate")
        with d2:
            st.number_input("District heating factor (kg CO₂/kWh)", min_value=0.0, max_value=0.5,
                            step=0.01, format="%.3f", key="de_dh_ef")
            fh("Use your network's published factor — it ranges 0.05–0.25.")

    section("Systems & building condition")
    s1, s2, s3 = st.columns(3)
    with s1:
        st.number_input("Design flow temperature (°C)", min_value=30, max_value=90, step=5,
                        key="de_flow_temp")
        fh("≤55 °C lets a full heat pump run efficiently; otherwise envelope work comes first.")
        st.number_input("Boiler age (years)", min_value=0, max_value=60, step=1, key="de_boiler_age")
        st.number_input("Dwellings / units (Nutzungseinheiten)", min_value=1, step=1,
                        key="de_units", placeholder="Optional")
        fh("From 6 units, GModG §60b requires a dated heating inspection (pre-2009 systems by "
           "30 Sep 2027).")
        st.checkbox("Hydraulic balancing done", key="de_hydraulic")
    with s2:
        st.selectbox("Windows", list(WINDOW_LABELS), key="de_windows")
        st.checkbox("Facade insulated (WDVS)", key="de_facade")
        st.checkbox("Roof / top-floor ceiling insulated", key="de_roof")
        st.checkbox("Unheated basement below ground floor", key="de_basement")
    with s3:
        st.selectbox("Ventilation", VENT_LABELS, key="de_vent")
        st.selectbox("Building automation (EN 15232)", AUTOMATION_LABELS, key="de_automation")
        st.checkbox("Mechanical cooling", key="de_cooling")
        if S.get("de_cooling"):
            st.number_input("Cooling system age (years)", min_value=0, max_value=50,
                            key="de_cooling_age")
    t1, t2, t3 = st.columns(3)
    with t1:
        st.checkbox("LED lighting throughout", key="de_led")
    with t2:
        st.checkbox("Existing rooftop PV", key="de_pv")
    with t3:
        st.checkbox("Existing solar thermal", key="de_solar")

    section("Funding eligibility (BEG)")
    f1, f2 = st.columns(2)
    with f1:
        st.checkbox("Building has an iSFP / Sanierungsfahrplan", key="de_isfp")
        fh("+5% BEG bonus on envelope and system measures. The iSFP is a residential "
           "instrument — confirm eligibility for non-residential buildings.")
        st.checkbox("Heat pump with natural refrigerant or ground source", key="de_hp_eff")
        fh("BEG efficiency bonus +5%.")
    with f2:
        st.checkbox("Owner-occupied residential", key="de_owner")
        fh("Unlocks the BEG Klimageschwindigkeits-bonus (+20%) for old fossil heating.")
        if S.get("de_owner"):
            st.checkbox("Household taxable income ≤ €40,000", key="de_income")

    section("Wärmeplan check")
    render_waermeplan_check(S, fh)


def render_waermeplan_check(S, fh) -> None:
    plz = S.get("de_plz", "").strip()
    if len(plz) != 5 or not plz.isdigit():
        fh("Enter a valid PLZ to run the Wärmeplan check.")
        return
    pre = check_waermeplan(plz)
    pop = pre.population_class
    if pre.municipality is None:
        st.selectbox("Municipality size", list(POP_LABELS), key="de_pop")
        pop = POP_LABELS[S["de_pop"]]
    res = check_waermeplan(plz, population_class=pop)
    tone = "vrd-gap-met" if res.designated_pathway else "vrd-gap-close"
    st.markdown(
        f'<div class="{tone}">' + "<br>".join(escape(m) for m in res.messages) + "</div>",
        unsafe_allow_html=True,
    )
    if res.designated_pathway and S.get("de_pathway") == WaermeplanPathway.UNKNOWN.value:
        S["de_pathway"] = res.designated_pathway.value
    st.selectbox("Designated heating pathway (from the municipal Wärmeplan)", PATHWAY_LABELS,
                 key="de_pathway")
    fh("District heating area → district heating connection (H08). Hydrogen area → H₂-ready "
       "boiler as a bridge (H05). Heat pump area or unknown → heat pump (H06/H07).")
    if S.get("de_heat") != HeatingSystem.DISTRICT_HEATING.value:
        st.checkbox("District heating network available at this address", key="de_dh_avail")


def validate(S) -> list[str]:
    if is_portfolio_mode(S):
        return [] if S.get("de_csv_buildings") else [
            "Upload a German portfolio CSV without errors before continuing."]
    errs = []
    try:
        plz_to_din_zone(S.get("de_plz", ""))
    except ValueError as e:
        errs.append(str(e))
    if not S.get("de_name", "").strip():
        errs.append("Building name is required.")
    if S.get("de_elec_kwh", 0) <= 0:
        errs.append("Annual electricity must be greater than 0.")
    if HeatingSystem(S["de_heat"]) != HeatingSystem.HEAT_PUMP and S.get("de_fuel_kwh", 0) <= 0:
        errs.append("Heating fuel / district heat consumption must be greater than 0.")
    return errs


def build_german_building(S, budget_tier: BudgetTier) -> GermanBuilding:
    heat = HeatingSystem(S["de_heat"])
    vent = S.get("de_vent", VENT_LABELS[0])
    pop = None
    if check_waermeplan(S["de_plz"]).municipality is None:
        pop = POP_LABELS.get(S.get("de_pop"))
    return GermanBuilding(
        name=S["de_name"].strip(),
        building_type=_TYPE_OF[S["de_type"]],
        plz=S["de_plz"].strip(),
        city=S.get("de_city", ""),
        din_zone=ZONE_LABELS.index(S["de_zone"]) + 1,
        area_m2=float(S["de_area"]),
        num_floors=int(S["de_floors"]),
        year_built=int(S["de_year"]),
        electricity_kwh=float(S["de_elec_kwh"]),
        heating_system=heat,
        heating_fuel_kwh=0.0 if heat == HeatingSystem.HEAT_PUMP else float(S["de_fuel_kwh"]),
        electricity_rate=float(S["de_elec_rate"]),
        heating_fuel_rate=float(S["de_dh_rate"] if heat == HeatingSystem.DISTRICT_HEATING
                                else S["de_fuel_rate"]),
        district_heating_rate=float(S["de_dh_rate"]),
        district_heating_ef=float(S["de_dh_ef"]),
        district_heating_available=bool(S.get("de_dh_avail")),
        flow_temp_c=int(S["de_flow_temp"]),
        boiler_age_years=int(S["de_boiler_age"]),
        num_units=int(S["de_units"]) if S.get("de_units") is not None else None,
        hydraulic_balancing_done=bool(S.get("de_hydraulic")),
        facade_insulated=bool(S.get("de_facade")),
        window_type=WINDOW_LABELS[S["de_windows"]],
        roof_insulated=bool(S.get("de_roof")),
        has_unheated_basement=bool(S.get("de_basement")),
        has_mechanical_ventilation=vent != VENT_LABELS[0],
        ventilation_heat_recovery=vent == VENT_LABELS[2],
        has_mechanical_cooling=bool(S.get("de_cooling")),
        cooling_system_age_years=int(S.get("de_cooling_age", 0)) if S.get("de_cooling") else 0,
        lighting_led=bool(S.get("de_led")),
        automation_class=AutomationClass(S["de_automation"]),
        has_pv=bool(S.get("de_pv")),
        has_solar_thermal=bool(S.get("de_solar")),
        has_isfp=bool(S.get("de_isfp")),
        owner_occupied_residential=bool(S.get("de_owner")),
        income_bonus_eligible=bool(S.get("de_owner")) and bool(S.get("de_income")),
        heat_pump_efficiency_bonus=bool(S.get("de_hp_eff")),
        waermeplan_pathway=WaermeplanPathway(S["de_pathway"]),
        municipality_population_class=pop,
        budget_tier=budget_tier,
    )


# Muted EPC scale (teal → amber → terracotta) matching the app palette
_EPC_COLORS = {"A+": "#2A7F6F", "A": "#4A9180", "B": "#7AA48A", "C": "#A7B486", "D": "#C9B873",
               "E": "#D4A843", "F": "#C78A48", "G": "#B26A43", "H": "#94503C"}


def epc_after_html(bd) -> str:
    """Both after-measures EPC values, side by side; the no-PV one is the honest baseline."""
    with_pv, no_pv = epc_after_lines(bd)
    est = (" Existing PV self-use is estimated and added back."
           if bd.get("existing_pv_estimated") else "")
    return (
        '<div class="vrd-sbti-cmp" style="margin-top:8px">'
        f'<div class="vrd-sbti-col">{escape(with_pv)}<br>'
        f'<span class="note">{bd["primary_eui_after"]:,.0f} kWh/(m²·a) primary</span></div>'
        f'<div class="vrd-sbti-col v2"><b>{escape(no_pv)}</b><br>'
        f'<span class="note">{bd["primary_eui_after_no_pv"]:,.0f} kWh/(m²·a) primary</span></div>'
        '</div>'
        f'<div class="note" style="margin-top:6px">{escape(NO_PV_EXPLAINER)}{est}</div>'
    )


def epc_benchmark_html(norm, bd=None) -> str:
    """EPC class scale with the building's class highlighted, plus kWh/m² figures.
    With roadmap details (bd), also shows both after-measures EPC values."""
    cells = "".join(
        f'<div style="flex:1;text-align:center;padding:6px 0;font-size:11px;font-weight:600;'
        f'color:{"#1B2A4A" if c in ("B", "C", "D", "E") else "white"};background:{_EPC_COLORS[c]};'
        f'{"outline:3px solid #1B2A4A;outline-offset:-3px;" if c == norm.epc_class else "opacity:0.55;"}">'
        f'{c}</div>'
        for c, _, _ in EPC_BANDS
    )
    ref = (f" · GEG Referenzgebäude (new office): <b>{norm.geg_reference_primary_kwh_m2:.0f}</b>"
           if norm.geg_reference_primary_kwh_m2 else "")
    return (
        '<div class="vrd-sbti-box">'
        '<h4>Energy performance (EPC class)</h4>'
        f'<div style="display:flex;border-radius:6px;overflow:hidden;margin:6px 0 10px">{cells}</div>'
        f'Final energy <b>{norm.final_eui_kwh_m2:,.0f} kWh/(m²·a)</b> '
        f'(climate-adjusted to Potsdam: {norm.climate_adjusted_final_eui_kwh_m2:,.0f}) · '
        f'Primary energy <b>{norm.primary_eui_kwh_m2:,.0f} kWh/(m²·a)</b>{ref}<br>'
        f'Class <b>{norm.epc_class}</b> — {escape(norm.epc_rating)}. '
        '<span class="note">Existing German offices average 150–180 kWh/(m²·a) final energy.</span>'
        + (f'<div class="note" style="margin-top:6px">{escape(EPC_NONRESIDENTIAL_NOTE)}</div>'
           if norm.epc_benchmark_only else "")
        + (('<h4 style="margin-top:12px">After the roadmap</h4>' + epc_after_html(bd)) if bd else "")
        + '</div>'
    )


def regulatory_panel_html(rm, money) -> str:
    """Results-page panel: Wärmeplan, GModG heating-law path, EPC change, BEG."""
    return "".join(regulatory_panels(rm, money))


def regulatory_panels(rm, money) -> list[str]:
    """One regulatory panel (HTML) per building."""
    out = []
    for bd in rm.locale_details.get("buildings", []):
        wp = bd["waermeplan"]
        steps = "".join(
            f"<li><b>{s['year'] or '—'} · {escape(s['ref'])}</b> — {escape(s['text'])}</li>"
            for s in bd["heating_law_path"]
        )
        notes = bd["selection_notes"] + bd["schedule_notes"]
        notes_html = ("<h4>Sequencing decisions</h4><ul>"
                      + "".join(f"<li>{escape(n)}</li>" for n in notes) + "</ul>") if notes else ""
        out.append(
            '<div class="vrd-sbti-box">'
            f'<h4>Wärmeplan — {escape(wp.municipality or "municipality not in bundled table")}</h4>'
            + "<br>".join(escape(m) for m in wp.messages[1:])
            + f'<br>Pathway used: <b>{escape(bd["pathway"])}</b>'
            f'<h4>Heating law path (GModG, formerly GEG)</h4><ul>{steps}</ul>'
            '<h4>EPC and funding</h4>'
            f'EPC today <b>{bd["epc_before"]}</b> ({bd["primary_eui_before"]:,.0f} kWh/m² primary). '
            f'{escape(bd["meps"])}'
            + epc_after_html(bd)
            + (f'<span class="note">{escape(EPC_NONRESIDENTIAL_NOTE)}</span>'
               if bd["epc_benchmark_only"] else "")
            + '<br>'
            f'BEG subsidies <b>{money(bd["beg_total_eur"])}</b>'
            + (f' + iSFP bonus <b>{money(bd["isfp_total_eur"])}</b>' if bd["isfp_total_eur"] else "")
            + ' — apply before signing contracts.'
            + notes_html
            + '</div>'
        )
    return out


# ─────────────────────────────────────────────────────────────────────
# Budget-constrained funded package (src/de/budget.py)
# ─────────────────────────────────────────────────────────────────────

BUDGET_PHASE_LABELS = ["Phase 1 only (near-term, default)", "Phases 1–2", "All phases (1–3)"]
BUDGET_PHASES_OF = dict(zip(BUDGET_PHASE_LABELS, (1, 2, 3)))


def render_funded_package(rm, money) -> None:
    """Funded package view: same FundedPackage object as the workbook and memo."""
    fp = rm.funded_package
    if fp is None:
        return
    multi = len(rm.portfolio.buildings) > 1
    with st.expander(f"Funded Package ({money(fp.budget_gross)} budget) · {fp.budget_period}",
                     expanded=True):
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Funded gross cost", money(fp.total_gross_cost),
                  f"{money(fp.headroom)} headroom", delta_color="off")
        c2.metric("Estimated grants (separate)", money(fp.total_estimated_grants),
                  f"net {money(fp.net_cost_after_grants)} if approved", delta_color="off")
        c3.metric("Funded CO₂ savings", f"{fp.funded_co2_savings_t:,.1f} t/yr",
                  f"{fp.funded_energy_savings_kwh:,.0f} kWh/yr", delta_color="off")
        c4.metric("SBTi target delivered", f"{min(fp.target_achieved_pct, 100):.0f}%",
                  f"gap {fp.target_gap_t:,.1f} t/yr" if fp.target_gap_t > 0 else "target met",
                  delta_color="off")
        st.caption(
            f"{len(fp.funded_measures)} measure(s) within {money(fp.budget_gross)} gross for "
            f"{fp.budget_period}. Grants (BEG/iSFP) are estimates shown separately — they do not "
            "expand the budget and require verification. Savings are recalculated for this "
            "package alone, stacked sequentially, so they are lower than the full roadmap "
            f"({fp.full_roadmap_co2_t:,.1f} t/yr) — the full roadmap remains below.")
        bundle_of = {(b.building, m): b.label for b in fp.bundles
                     if b.funded and len(b.member_ids) > 1 for m in b.member_ids}
        rows = []
        for a in fp.funded_measures:
            row = {"Measure": f"{a.ecm.ecm_id[7:]} {a.ecm.name}"}
            if multi:
                row["Building"] = a.building.name
            row.update({
                "Domain": a.ecm.domain.split(" (")[0],
                "Year": a.implementation_year,
                "Gross cost": money(a.installed_cost),
                "Est. grants": money(a.beg_subsidy_eur + a.isfp_bonus_eur),
                "kWh/yr saved": f"{a.final_energy_savings_kwh:,.0f}",
                "tCO₂e/yr": round(a.annual_co2_savings_tons, 2),
                "Bundle": bundle_of.get((a.building.name, a.ecm.ecm_id), "—"),
            })
            rows.append(row)
        if rows:
            st.dataframe(rows, width="stretch", hide_index=True)
        else:
            st.info("No measure fits within this budget.")
        if multi:
            st.markdown("**Per building (shared budget)**")
            st.dataframe([{"Building": r["building"], "Funded": r["funded"],
                           "Deferred": r["deferred"], "Gross cost": money(r["gross_cost"]),
                           "Est. grants": money(r["grants"]), "tCO₂e/yr": r["co2_t"]}
                          for r in fp.per_building], width="stretch", hide_index=True)

        st.markdown("**Deferred Measures**")
        if fp.deferred_measures:
            st.dataframe([{
                "Measure": f"{a.ecm.ecm_id[7:]} {a.ecm.name}",
                **({"Building": a.building.name} if multi else {}),
                "Gross cost": money(a.installed_cost),
                "MAC €/t": f"{a.mac:,.0f}",
                "Why": fp.deferred_reason.get((a.building.name, a.ecm.ecm_id), ""),
            } for a in fp.deferred_measures], width="stretch", hide_index=True)
        else:
            st.caption("None — every measure in the budget period is funded.")
        if fp.out_of_period_count:
            st.caption(f"{fp.out_of_period_count} further measure(s) fall after "
                       f"{fp.budget_period} and appear in the full roadmap phases.")

        if fp.urgent:
            st.markdown("**Urgent — Outside Budget**")
            for u in fp.urgent:
                st.error(f"ATTENTION: {u.measure.ecm.ecm_id[7:]} {u.measure.ecm.name} "
                         f"({u.measure.building.name}) has a regulatory deadline of "
                         f"{u.deadline_year} ({u.rule.name}) but falls outside the current "
                         f"budget. Shortfall: {money(u.shortfall)}.")
        for note in fp.former_deadlines:
            st.warning(note)
        with st.popover("How measures were prioritised"):
            st.markdown(escape(fp.prioritisation_method))
