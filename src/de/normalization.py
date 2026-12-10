"""
German energy normalization and benchmarking (spec §1.3, §2.4–2.6).

Final energy in kWh, intensities in kWh/(m²·a), primary energy via GEG
Anlage 4 factors, EPC class A+–H, climate adjustment to the GEG reference
climate (Potsdam), and emissions split into Scope 1 (on-site combustion) and
Scope 2 (electricity + district heat).
"""

from __future__ import annotations

from src.de.constants import (
    CO2_PRICE_DEFAULT_ESCALATION, CO2_PRICED_CARRIERS, EF_KG_PER_KWH, END_USE_PROFILES, GEG_REFERENCE_PRIMARY_OFFICE,
    PRIMARY_ENERGY_FACTORS, REFERENCE_ZONE, RESIDENTIAL_TYPES, SCOPE1_CARRIERS, co2_price_eur_per_t, epc_class,
)
from src.de.climate import zone_hdd
from src.de.models import GermanBuilding, GermanNormalizedEnergy
from src.models import BuildingType

KWH_TO_KBTU = 3.412
M2_TO_SF = 10.7639

# Share of a heat-pump building's electricity used for heating + DHW (assumption).
HEAT_PUMP_HEAT_SHARE_OF_ELEC = 0.40

_OFFICE_LIKE = {BuildingType.OFFICE, BuildingType.GOVERNMENT, BuildingType.MIXED_USE}

END_USES = ("heating", "dhw", "cooling", "lighting", "plug_loads", "ventilation", "other")


class MissingLocalInput(LookupError):
    """A non-German site lacks a site-supplied value the calculation needs."""


def emission_factor(carrier: str, building: GermanBuilding) -> float:
    """kg CO₂/kWh. Germany: EBeV gas factor per billed (Hs) kWh, UBA factors otherwise, and the building's district-heating factor.
    Elsewhere: only the site-supplied factor (no German default)."""
    if not building.is_germany:
        v = building.local_inputs.emission_factor(carrier)
        if v is None:
            raise MissingLocalInput(f"emission factor for {carrier}")
        return v
    if carrier == "district_heating":
        return building.district_heating_ef
    return EF_KG_PER_KWH[carrier]


def carrier_price(carrier: str, building: GermanBuilding) -> float:
    """Price per kWh as entered (GermanBuilding.fuel_tariff_co2 records whether a CO₂ charge is inside). Elsewhere than Germany: site-supplied tariff only."""
    if not building.is_germany:
        v = building.local_inputs.tariff(carrier)
        if v is None:
            raise MissingLocalInput(f"tariff for {carrier}")
        return v
    if carrier == "electricity":
        return building.electricity_rate
    if carrier == "district_heating":
        return building.district_heating_rate
    if carrier == building.heating_carrier:
        return building.heating_fuel_rate
    from src.de.constants import DEFAULT_RATES_EUR
    return DEFAULT_RATES_EUR[carrier]


def end_use_by_carrier(building: GermanBuilding) -> dict[str, dict[str, float]]:
    """Split consumption into end use → {carrier: kWh}."""
    profile = END_USE_PROFILES.get(building.building_type, END_USE_PROFILES[BuildingType.OFFICE])
    heat, elec_split = profile["heat_split"], profile["elec_split"]
    out: dict[str, dict[str, float]] = {u: {} for u in END_USES}

    elec = building.electricity_kwh
    carrier = building.heating_carrier
    if building.heating_system.name == "ELECTRIC_RESISTANCE":
        # Direct electric heating: the metered heating electricity (part of the total)
        heat_elec = building.heating_fuel_kwh
        out["heating"]["electricity"] = heat_elec * heat["heating"]
        out["dhw"]["electricity"] = heat_elec * heat["dhw"]
        elec -= heat_elec
    elif carrier == "electricity":
        heat_elec = elec * HEAT_PUMP_HEAT_SHARE_OF_ELEC
        out["heating"]["electricity"] = heat_elec * heat["heating"]
        out["dhw"]["electricity"] = heat_elec * heat["dhw"]
        elec -= heat_elec
    else:
        out["heating"][carrier] = building.heating_fuel_kwh * heat["heating"]
        out["dhw"][carrier] = building.heating_fuel_kwh * heat["dhw"]

    if not building.has_mechanical_cooling and elec_split.get("cooling", 0) > 0:
        # No mechanical cooling: spread the profile's cooling share over the other uses
        rest = 1.0 - elec_split["cooling"]
        elec_split = {u: (0.0 if u == "cooling" else v / rest) for u, v in elec_split.items()}
    for use, share in elec_split.items():
        out[use]["electricity"] = out[use].get("electricity", 0.0) + elec * share
    return out


def carrier_totals(end_use_kwh: dict[str, dict[str, float]]) -> dict[str, float]:
    totals: dict[str, float] = {}
    for by_carrier in end_use_kwh.values():
        for c, kwh in by_carrier.items():
            totals[c] = totals.get(c, 0.0) + kwh
    return totals


def emissions_by_scope(totals: dict[str, float], building: GermanBuilding) -> tuple[float, float]:
    """(Scope 1, Scope 2) in tCO₂e for carrier totals in kWh."""
    s1 = s2 = 0.0
    for c, kwh in totals.items():
        t = kwh * emission_factor(c, building) / 1000.0
        if c in SCOPE1_CARRIERS:
            s1 += t
        else:
            s2 += t
    return s1, s2


def primary_energy_kwh(totals: dict[str, float]) -> float:
    return sum(kwh * PRIMARY_ENERGY_FACTORS[c] for c, kwh in totals.items())


def _charged_fuel(b: GermanBuilding) -> bool:
    return b.heating_carrier in CO2_PRICED_CARRIERS


def gas_input_text(b: GermanBuilding) -> str:
    """How the site's gas kWh were entered and what the model did with them."""
    if b.heating_fuel_kwh_entered is not None:
        return (f"{b.heating_fuel_kwh_entered:,.0f} kWh net (Heizwert, Hi) ÷ 0.903 = "
                f"{b.heating_fuel_kwh:,.0f} kWh gross")
    return f"{b.heating_fuel_kwh:,.0f} kWh gross (billed, Brennwert, Hs): not converted"


def tariff_status_text(b: GermanBuilding) -> str:
    """The recorded CO₂ status of the site's fuel tariff and what the model does with it."""
    if not _charged_fuel(b):
        return "No gas, oil or LPG tariff: no CO₂ cost applies"
    if b.fuel_tariff_co2 == "included":
        if b.tariff_co2_price is None:
            return ("Already includes the CO₂ charge (amount not recorded): none added, "
                    "and future rises are not modelled")
        return (f"Already includes the CO₂ charge at €{b.tariff_co2_price:g}/t: "
                "only the price above that is added")
    if b.fuel_tariff_co2 == "excluded":
        return "Excludes the CO₂ charge: added separately"
    return "Not recorded: treated as excluding the CO₂ charge. Check the bill"


def added_carbon_price(b: GermanBuilding, year: int, escalation: float | None) -> float:
    """€/t to add to the site's fuel tariff. ``escalation`` None = carbon cost switched off.
    A charge already inside the tariff is never added again."""
    if escalation is None:
        return 0.0
    if not b.is_germany:
        return b.local_inputs.carbon_price_value() or 0.0
    path = co2_price_eur_per_t(year, escalation)
    if b.fuel_tariff_co2 == "included" and _charged_fuel(b):
        return 0.0 if b.tariff_co2_price is None else max(0.0, path - b.tariff_co2_price)
    return path


def carbon_price_already_paid(b: GermanBuilding, year: int, escalation: float | None) -> float:
    """€/t a tonne of charged fuel already carries in the financial case: the charge inside
    the tariff plus what the model adds."""
    inside = 0.0
    if b.is_germany and b.fuel_tariff_co2 == "included" and _charged_fuel(b):
        inside = (b.tariff_co2_price if b.tariff_co2_price is not None
                  else co2_price_eur_per_t(year, 0.0))
    return inside + added_carbon_price(b, year, escalation)


def reference_carbon_saving(totals: dict[str, float], b: GermanBuilding, year: int) -> float:
    """Carbon cost on the fixed reference path used only to rank measures: the default
    path, whatever the run's carbon assumptions and the tariff's recorded status."""
    price = (co2_price_eur_per_t(year) if b.is_germany
             else b.local_inputs.carbon_price_value() or 0.0)
    return sum(totals[c] * emission_factor(c, b) / 1000.0 * price
               for c in CO2_PRICED_CARRIERS if totals.get(c)) if price else 0.0


def site_carbon_levy(totals: dict[str, float], building: GermanBuilding, year: int,
                     escalation: float | None = CO2_PRICE_DEFAULT_ESCALATION) -> float:
    """Carbon cost on fossil heating fuels that the tariff does not already contain.
    Germany: BEHG / EU ETS 2 path. Elsewhere: a site-supplied flat price, if any.
    ``escalation`` None = switched off."""
    price = added_carbon_price(building, year, escalation)
    if not price:
        return 0.0
    return sum(totals[c] * emission_factor(c, building) / 1000.0 * price
               for c in CO2_PRICED_CARRIERS if totals.get(c))


def normalize_german_building(building: GermanBuilding, base_year: int,
                              carbon_cost: bool = True) -> GermanNormalizedEnergy:
    if not building.is_germany:
        return _normalize_screening_site(building, carbon_cost)
    area = building.area_m2
    end_use = end_use_by_carrier(building)
    totals = carrier_totals(end_use)

    final_kwh = sum(totals.values())
    primary_kwh = primary_energy_kwh(totals)
    final_eui = final_kwh / area
    primary_eui = primary_kwh / area

    # Climate adjustment of space heating to the GEG reference climate (Potsdam)
    hdd = zone_hdd(building.din_zone)
    heating_kwh = sum(end_use["heating"].values())
    adjusted_final = final_kwh - heating_kwh + heating_kwh * zone_hdd(REFERENCE_ZONE) / hdd

    s1, s2 = emissions_by_scope(totals, building)
    elec_t = totals.get("electricity", 0.0) * EF_KG_PER_KWH["electricity"] / 1000.0
    dh_t = totals.get("district_heating", 0.0) * building.district_heating_ef / 1000.0

    levy = site_carbon_levy(totals, building, base_year,
                            CO2_PRICE_DEFAULT_ESCALATION if carbon_cost else None)
    cost = sum(kwh * carrier_price(c, building) for c, kwh in totals.items()) + levy

    cls, rating = epc_class(primary_eui)
    sf = area * M2_TO_SF
    heat_fuel_kwh = 0.0 if building.heating_carrier == "electricity" else building.heating_fuel_kwh

    breakdown_kbtu = {
        ("water_heating" if u == "dhw" else u): sum(v.values()) * KWH_TO_KBTU
        for u, v in end_use.items()
    }

    return GermanNormalizedEnergy(
        building_name=building.name,
        total_kbtu=final_kwh * KWH_TO_KBTU,
        total_source_kbtu=primary_kwh * KWH_TO_KBTU,
        site_eui=round(final_kwh * KWH_TO_KBTU / sf, 1),
        source_eui=round(primary_kwh * KWH_TO_KBTU / sf, 1),
        electricity_kbtu=building.electricity_kwh * KWH_TO_KBTU,
        gas_kbtu=heat_fuel_kwh * KWH_TO_KBTU,
        other_kbtu=0.0,
        weather_normalized_eui=round(adjusted_final * KWH_TO_KBTU / sf, 1),
        hdd_65=0.0,
        cdd_65=0.0,
        energy_star_score=None,
        cbecs_median_eui=0.0,
        cbecs_percentile=0.0,
        eui_vs_median_pct=0.0,
        total_energy_cost=round(cost, 2),
        cost_per_sf=round(cost / sf, 2),
        electricity_co2_tons=round(elec_t, 2),
        gas_co2_tons=round(s1, 2),
        other_co2_tons=round(dh_t, 2),
        total_co2_tons=round(s1 + s2, 2),
        carbon_intensity=round((s1 + s2) * 1000.0 / area, 2),   # kg CO₂/m²
        estimated_end_use_breakdown=breakdown_kbtu,
        scope1_co2_tons=round(s1, 2),
        scope2_co2_tons=round(s2, 2),
        area_m2=area,
        din_zone=building.din_zone,
        din_zone_hdd=hdd,
        heating_system=building.heating_system.value,
        heating_carrier=building.heating_carrier,
        electricity_kwh=building.electricity_kwh,
        heating_fuel_kwh=heat_fuel_kwh,
        final_energy_kwh=round(final_kwh),
        primary_energy_kwh=round(primary_kwh),
        final_eui_kwh_m2=round(final_eui, 1),
        primary_eui_kwh_m2=round(primary_eui, 1),
        climate_adjusted_final_eui_kwh_m2=round(adjusted_final / area, 1),
        epc_class=cls,
        epc_rating=rating,
        epc_benchmark_only=building.building_type not in RESIDENTIAL_TYPES,
        geg_reference_primary_kwh_m2=(
            GEG_REFERENCE_PRIMARY_OFFICE if building.building_type in _OFFICE_LIKE else None
        ),
        co2_levy_eur=round(levy, 2),
        end_use_kwh=end_use,
    )


def _normalize_screening_site(building: GermanBuilding, carbon_cost: bool = True) -> GermanNormalizedEnergy:
    """Baseline for a European site outside Germany: energy, site-supplied factors and
    tariffs only. No primary-energy factors, climate zone or benchmark band (German
    references) — benchmarks are not assessed."""
    area = building.area_m2
    end_use = end_use_by_carrier(building)
    totals = carrier_totals(end_use)
    final_kwh = sum(totals.values())
    s1, s2 = emissions_by_scope(totals, building)
    elec_t = totals.get("electricity", 0.0) * emission_factor("electricity", building) / 1000.0
    dh_t = (totals.get("district_heating", 0.0) * emission_factor("district_heating", building) / 1000.0
            if totals.get("district_heating") else 0.0)
    levy = site_carbon_levy(totals, building, 0, 0.0 if carbon_cost else None)
    cost = sum(kwh * carrier_price(c, building) for c, kwh in totals.items()) + levy
    sf = area * M2_TO_SF
    heat_fuel_kwh = 0.0 if building.heating_carrier == "electricity" else building.heating_fuel_kwh
    return GermanNormalizedEnergy(
        building_name=building.name,
        total_kbtu=final_kwh * KWH_TO_KBTU, total_source_kbtu=0.0,
        site_eui=round(final_kwh * KWH_TO_KBTU / sf, 1), source_eui=0.0,
        electricity_kbtu=building.electricity_kwh * KWH_TO_KBTU,
        gas_kbtu=heat_fuel_kwh * KWH_TO_KBTU, other_kbtu=0.0,
        weather_normalized_eui=round(final_kwh * KWH_TO_KBTU / sf, 1),
        hdd_65=0.0, cdd_65=0.0, energy_star_score=None,
        cbecs_median_eui=0.0, cbecs_percentile=0.0, eui_vs_median_pct=0.0,
        total_energy_cost=round(cost, 2), cost_per_sf=round(cost / sf, 2),
        electricity_co2_tons=round(elec_t, 2), gas_co2_tons=round(s1, 2), other_co2_tons=round(dh_t, 2),
        total_co2_tons=round(s1 + s2, 2), carbon_intensity=round((s1 + s2) * 1000.0 / area, 2),
        estimated_end_use_breakdown={("water_heating" if u == "dhw" else u): sum(v.values()) * KWH_TO_KBTU
                                     for u, v in end_use.items()},
        scope1_co2_tons=round(s1, 2), scope2_co2_tons=round(s2, 2),
        area_m2=area, din_zone=None, din_zone_hdd=0,
        heating_system=building.heating_system.value, heating_carrier=building.heating_carrier,
        electricity_kwh=building.electricity_kwh, heating_fuel_kwh=heat_fuel_kwh,
        final_energy_kwh=round(final_kwh), primary_energy_kwh=0,
        final_eui_kwh_m2=round(final_kwh / area, 1), primary_eui_kwh_m2=0.0,
        climate_adjusted_final_eui_kwh_m2=round(final_kwh / area, 1),
        epc_class="", epc_rating="", epc_benchmark_only=True, benchmark_assessed=False,
        geg_reference_primary_kwh_m2=None, co2_levy_eur=round(levy, 2), end_use_kwh=end_use,
    )
