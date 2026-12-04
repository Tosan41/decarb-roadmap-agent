"""Shared CLI/batch enum string → model mappings."""

from src.impact_ppa.models import OfftakeStructure, Technology

TECH_MAP = {
    "solar_utility":    Technology.SOLAR_UTILITY,
    "solar_distributed":Technology.SOLAR_DISTRIBUTED,
    "onshore_wind":     Technology.ONSHORE_WIND,
    "offshore_wind":    Technology.OFFSHORE_WIND,
    "battery_storage":  Technology.BATTERY_STORAGE,
    "solar_storage":    Technology.SOLAR_STORAGE,
    "geothermal":       Technology.GEOTHERMAL,
    "biomass":          Technology.BIOMASS,
}

OFFTAKE_MAP = {
    "physical_ppa":    OfftakeStructure.PHYSICAL_PPA,
    "vppa":            OfftakeStructure.VPPA,
    "aggregated_ppa":  OfftakeStructure.AGGREGATED_PPA,
    "bundled_recs":    OfftakeStructure.BUNDLED_RECS,
    "community_solar": OfftakeStructure.COMMUNITY_SOLAR,
}
