"""
Convert ImpactAnalysis objects to plain dicts for JSON export.
"""

from src.impact_ppa.models import ImpactAnalysis, DimensionScore


def _dim_to_dict(d: DimensionScore) -> dict:
    return {
        "dimension": d.dimension,
        "score": round(d.score, 2),
        "monetized_value": round(d.monetized_value, 2),
        "monetized_npv": round(d.monetized_npv, 2),
        "data_quality_flag": d.data_quality_flag,
        "sub_scores": {k: round(v, 2) for k, v in d.sub_scores.items()},
        "key_metrics": {
            k: (round(v, 4) if isinstance(v, float) else v)
            for k, v in d.key_metrics.items()
        },
    }


def result_to_dict(result: ImpactAnalysis) -> dict:
    """Serialise a complete ImpactAnalysis to a JSON-safe dict."""
    p = result.project
    return {
        "project": {
            "name": p.name,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "state": p.state,
            "county": p.county,
            "capacity_mw": p.capacity_mw,
            "technology": p.technology.value,
            "offtake_structure": p.offtake_structure.value,
            "contract_term_years": p.contract_term_years,
            "cod_year": p.cod_year,
            "developer": p.developer,
        },
        "synthesis": {
            "composite_score": round(result.composite_score, 2),
            "grand_unified_npv": round(result.grand_unified_npv, 2),
            "monetised_overlap": result.monetised_overlap,
            "dimension_weights": result.dimension_weights,
            "ej_community_flag": result.ej_community_flag,
            "ira_energy_community": result.ira_energy_community,
            "engagement_priority": result.engagement_priority,
            "ejscreen_fallback": result.ej_data.is_ejscreen_fallback,
            "ejscreen_fallback_timestamp": result.ej_data.ejscreen_fallback_timestamp,
        },
        "dimensions": {
            "public_health":        _dim_to_dict(result.public_health),
            "economic_development": _dim_to_dict(result.economic_development),
            "ecosystem_services":   _dim_to_dict(result.ecosystem_services),
            "community_benefits":   _dim_to_dict(result.community_benefits),
            "grid_reliability":     _dim_to_dict(result.grid_reliability),
        },
        "raw_data": {
            "ejscreen": {
                "pm25": result.ej_data.pm25,
                "ozone": result.ej_data.ozone,
                "ej_index": result.ej_data.ej_index,
                "pollution_burden": result.ej_data.pollution_burden,
                "pct_minority": result.ej_data.pct_minority,
                "pct_low_income": result.ej_data.pct_low_income,
            },
            "census": {
                "median_household_income": result.census_data.median_household_income,
                "unemployment_rate": result.census_data.unemployment_rate,
                "poverty_rate": result.census_data.poverty_rate,
                "population": result.census_data.population,
            },
            "grid": {
                "egrid_subregion": result.grid_data.egrid_subregion,
                "grid_emission_factor": result.grid_data.grid_emission_factor,
                "coal_pct": result.grid_data.coal_pct,
                "gas_pct": result.grid_data.gas_pct,
                "renewable_pct": result.grid_data.renewable_pct,
            },
            "avert": {
                "avoided_co2_tons": result.avert_data.avoided_co2_tons,
                "avoided_nox_lbs": result.avert_data.avoided_nox_lbs,
                "avoided_so2_lbs": result.avert_data.avoided_so2_lbs,
                "avoided_pm25_lbs": result.avert_data.avoided_pm25_lbs,
            },
        },
    }
