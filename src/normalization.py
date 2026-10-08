"""
Energy normalization layer.

Converts raw building energy data (kWh, therms, etc.) to kBtu, computes
site/source EUI, performs weather normalization, benchmarks against CBECS,
calculates GHG emissions, and estimates end-use breakdowns.
"""

from __future__ import annotations
from src.models import BuildingProfile, NormalizedEnergy, FuelType, ClimateZone
from src.egrid import get_subregion
from src.weather import get_climate_normals, zip_to_climate_zone
from src.benchmarking import (
    get_cbecs_median_eui,
    get_end_use_breakdown,
    estimate_percentile,
    estimate_energy_star_score,
)

# kBtu conversion factors from native units
KBTU_FACTORS: dict[str, float] = {
    "kwh":                    3.412,
    "therms":               100.0,
    "gallons_fuel_oil_2":   138.5,
    "gallons_fuel_oil_4":   145.1,
    "gallons_propane":       91.5,
    "lbs_steam":              1.194,
    "ton_hours_chw":         12.0,
    "mcf_gas":             1028.0,
    "tons_coal":          22000.0,
    "mmbtu":               1000.0,
}

# EPA Portfolio Manager source-to-site multipliers (unitless)
SOURCE_ENERGY_FACTORS: dict[FuelType, float] = {
    FuelType.ELECTRICITY:   2.80,
    FuelType.NATURAL_GAS:   1.05,
    FuelType.FUEL_OIL_2:    1.01,
    FuelType.FUEL_OIL_4:    1.01,
    FuelType.PROPANE:       1.01,
    FuelType.STEAM:         1.20,
    FuelType.CHILLED_WATER: 1.00,
    FuelType.BIOMASS:       1.00,
    FuelType.COAL:          1.00,
}

# EPA GHG emission factors for combustion (tCO2e per native unit)
# Electricity is passed as a parameter (grid-region-specific).
EMISSION_FACTORS: dict[FuelType, float | None] = {
    FuelType.ELECTRICITY:   None,       # tCO2e/MWh — from eGRID parameter
    FuelType.NATURAL_GAS:   0.00531,    # tCO2e/therm
    FuelType.FUEL_OIL_2:    0.01016,    # tCO2e/gallon
    FuelType.FUEL_OIL_4:    0.01096,    # tCO2e/gallon
    FuelType.PROPANE:       0.00574,    # tCO2e/gallon
    FuelType.STEAM:         0.00006,    # tCO2e/lb
    FuelType.COAL:          2.23,       # tCO2e/short ton
    FuelType.CHILLED_WATER: 0.0,
    FuelType.BIOMASS:       0.0,
}

# Fraction of heating and cooling energy in total site energy, used for
# weather normalization.  Values are building-type averages; the actual
# split in normalize_building() is derived from the end-use breakdown.
_HVAC_HEAT_FRAC_DEFAULT = 0.28
_HVAC_COOL_FRAC_DEFAULT = 0.13


def _weather_normalize(
    site_eui: float,
    heating_frac: float,
    cooling_frac: float,
    climate_zone: ClimateZone,
) -> float:
    """Return weather-normalized site EUI using an HDD/CDD ratio adjustment.

    Heating and cooling fractions of site_eui are scaled to the climate-zone
    30-year normals.  The base load (plug loads, lighting, etc.) is unchanged.
    When actual conditions equal normals, returns site_eui unchanged.
    """
    normals = get_climate_normals(climate_zone)
    normal_hdd = normals["hdd_65"]
    normal_cdd = normals["cdd_65"]

    # Approximate actual HDD/CDD from normals (single-year data not available
    # without live weather API, so we use normals directly → ratio = 1).
    heat_eui = site_eui * heating_frac
    cool_eui = site_eui * cooling_frac
    base_eui = site_eui - heat_eui - cool_eui

    # Ratio of normal to actual; without actual data, ratio = 1
    heat_ratio = 1.0
    cool_ratio = 1.0

    return base_eui + heat_eui * heat_ratio + cool_eui * cool_ratio


def normalize_building(
    building: BuildingProfile,
    electricity_ef: float | None = None,
    weather_data: dict | None = None,
) -> NormalizedEnergy:
    """Normalize a building's energy data and return a NormalizedEnergy record.

    Parameters
    ----------
    building:
        Populated BuildingProfile instance.
    electricity_ef:
        Grid emission factor in tCO2e/MWh.  If None, derived automatically
        from building.state via the eGRID subregion table.
    weather_data:
        Optional dict with keys "actual_hdd" and "actual_cdd".  When provided,
        weather normalization uses these values instead of defaulting to normals.
    """
    area = building.gross_area_sf

    # ------------------------------------------------------------------ #
    # Step 1: Convert to kBtu                                             #
    # ------------------------------------------------------------------ #
    elec_kbtu = building.electricity_kwh * KBTU_FACTORS["kwh"]
    gas_kbtu  = building.natural_gas_therms * KBTU_FACTORS["therms"]

    # Other fuels (future extension; current models use only elec + gas)
    other_kbtu = 0.0
    for fuel_key, amount in (building.other_fuels or {}).items():
        factor = KBTU_FACTORS.get(fuel_key, 0.0)
        other_kbtu += amount * factor

    total_kbtu = elec_kbtu + gas_kbtu + other_kbtu

    # ------------------------------------------------------------------ #
    # Step 2: Site EUI                                                    #
    # ------------------------------------------------------------------ #
    site_eui = total_kbtu / area if area > 0 else 0.0

    # ------------------------------------------------------------------ #
    # Step 3: Source EUI                                                  #
    # ------------------------------------------------------------------ #
    elec_source  = elec_kbtu * SOURCE_ENERGY_FACTORS[FuelType.ELECTRICITY]
    gas_source   = gas_kbtu  * SOURCE_ENERGY_FACTORS[FuelType.NATURAL_GAS]
    other_source = other_kbtu  # simplified: assume 1.0 factor for other fuels
    total_source = elec_source + gas_source + other_source
    source_eui   = total_source / area if area > 0 else 0.0

    # ------------------------------------------------------------------ #
    # Step 4: Weather normalization                                       #
    # ------------------------------------------------------------------ #
    end_use = get_end_use_breakdown(building.building_type)
    heating_frac = end_use.get("heating", _HVAC_HEAT_FRAC_DEFAULT)
    cooling_frac = end_use.get("cooling", _HVAC_COOL_FRAC_DEFAULT)

    if weather_data:
        normals = get_climate_normals(building.climate_zone)
        heat_ratio = (
            normals["hdd_65"] / weather_data["actual_hdd"]
            if weather_data.get("actual_hdd", 0) > 0 else 1.0
        )
        cool_ratio = (
            normals["cdd_65"] / weather_data["actual_cdd"]
            if weather_data.get("actual_cdd", 0) > 0 else 1.0
        )
        heat_eui = site_eui * heating_frac * heat_ratio
        cool_eui = site_eui * cooling_frac * cool_ratio
        base_eui = site_eui * (1.0 - heating_frac - cooling_frac)
        weather_norm_eui = base_eui + heat_eui + cool_eui
    else:
        weather_norm_eui = _weather_normalize(
            site_eui, heating_frac, cooling_frac, building.climate_zone
        )

    # ------------------------------------------------------------------ #
    # Step 5: CBECS benchmarking                                          #
    # ------------------------------------------------------------------ #
    cbecs_median    = get_cbecs_median_eui(building.building_type)
    eui_vs_median   = ((site_eui - cbecs_median) / cbecs_median * 100.0
                       if cbecs_median > 0 else 0.0)
    cbecs_percentile = estimate_percentile(building.building_type, site_eui)
    energy_star_score = estimate_energy_star_score(
        building.building_type, source_eui
    )

    # ------------------------------------------------------------------ #
    # Step 6: Emissions                                                   #
    # ------------------------------------------------------------------ #
    # Resolve electricity emission factor
    if electricity_ef is None:
        _, egrid_data = get_subregion(building.state)
        electricity_ef = egrid_data["ef"]  # tCO2e/MWh

    elec_mwh   = building.electricity_kwh / 1000.0
    elec_co2   = elec_mwh * electricity_ef
    gas_co2    = building.natural_gas_therms * EMISSION_FACTORS[FuelType.NATURAL_GAS]
    total_co2  = elec_co2 + gas_co2

    carbon_intensity = (total_co2 * 1000.0) / area if area > 0 else 0.0  # kgCO2e/sf

    # ------------------------------------------------------------------ #
    # Step 6b: Energy cost                                                #
    # ------------------------------------------------------------------ #
    elec_cost   = building.electricity_kwh * building.electricity_rate
    gas_cost    = building.natural_gas_therms * building.gas_rate
    demand_cost = (
        building.peak_demand_kw * building.demand_charge * 12.0
        if building.peak_demand_kw and building.demand_charge else 0.0
    )
    total_cost  = elec_cost + gas_cost + demand_cost
    cost_per_sf = total_cost / area if area > 0 else 0.0

    # ------------------------------------------------------------------ #
    # Step 7: End-use breakdown (kBtu)                                    #
    # ------------------------------------------------------------------ #
    end_use_kbtu = {k: v * total_kbtu for k, v in end_use.items()}

    normals = get_climate_normals(building.climate_zone)

    return NormalizedEnergy(
        building_name=building.name,
        # Site energy
        electricity_kbtu=elec_kbtu,
        gas_kbtu=gas_kbtu,
        other_kbtu=other_kbtu,
        total_kbtu=total_kbtu,
        total_source_kbtu=total_source,
        site_eui=round(site_eui, 1),
        # Source energy
        source_eui=round(source_eui, 1),
        # Weather-normalized
        weather_normalized_eui=round(weather_norm_eui, 1),
        hdd_65=normals["hdd_65"],
        cdd_65=normals["cdd_65"],
        # CBECS benchmarking
        cbecs_median_eui=cbecs_median,
        eui_vs_median_pct=round(eui_vs_median, 1),
        cbecs_percentile=round(cbecs_percentile, 1),
        energy_star_score=energy_star_score,
        # Emissions
        electricity_co2_tons=round(elec_co2, 2),
        gas_co2_tons=round(gas_co2, 2),
        other_co2_tons=0.0,
        total_co2_tons=round(total_co2, 2),
        carbon_intensity=round(carbon_intensity, 2),
        # Cost
        total_energy_cost=round(total_cost, 2),
        cost_per_sf=round(cost_per_sf, 2),
        # End-use breakdown
        estimated_end_use_breakdown=end_use_kbtu,
    )
