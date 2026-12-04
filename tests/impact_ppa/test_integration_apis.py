"""
Integration tests — real API calls, no mocks.

Run with:  pytest -m integration -v

These tests hit the live Census Geocoder, EJScreen, and Census ACS APIs.
They are excluded from the default test run (no -m flag) because:
  - they require a network connection
  - EJScreen has no SLA and occasionally returns unexpected shapes
  - ACS requires a valid CENSUS_API_KEY env var

Test location: Philadelphia City Hall
    Latitude:  39.9526
    Longitude: -75.1652
    State:     Pennsylvania (FIPS 42)
    County:    Philadelphia County (FIPS 101)

This is the canonical test location called out in the spec (Section 9, Phase 2).
"""

import os
import pytest

# Skip the entire module if no Census API key is set
CENSUS_KEY = os.getenv("CENSUS_API_KEY", "")
EIA_KEY    = os.getenv("EIA_API_KEY", "")

PHILLY_LAT = 39.9526
PHILLY_LNG = -75.1652

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# Geocoder
# ---------------------------------------------------------------------------

class TestGeocodeIntegration:

    def test_philadelphia_returns_pennsylvania(self):
        from src.impact_ppa.api.census import geocode_to_fips
        result = geocode_to_fips(PHILLY_LAT, PHILLY_LNG)
        assert result["state_fips"] == "42", (
            f"Expected Pennsylvania (FIPS 42), got {result['state_fips']}"
        )

    def test_philadelphia_returns_correct_county(self):
        from src.impact_ppa.api.census import geocode_to_fips
        result = geocode_to_fips(PHILLY_LAT, PHILLY_LNG)
        # Philadelphia County is FIPS 101
        assert result["county_fips"] == "101", (
            f"Expected Philadelphia County (FIPS 101), got {result['county_fips']}"
        )

    def test_geocoder_result_has_11_digit_geoid(self):
        from src.impact_ppa.api.census import geocode_to_fips
        result = geocode_to_fips(PHILLY_LAT, PHILLY_LNG)
        assert len(result["geoid"]) == 11, (
            f"GEOID should be 11 digits (state+county+tract), got '{result['geoid']}'"
        )

    def test_geocoder_result_has_6_digit_tract(self):
        from src.impact_ppa.api.census import geocode_to_fips
        result = geocode_to_fips(PHILLY_LAT, PHILLY_LNG)
        assert len(result["tract"]) == 6, (
            f"Tract should be 6 digits, got '{result['tract']}'"
        )

    def test_geocoder_caches_result(self):
        """Second call for same coords should hit the file cache, not the network."""
        import time
        from src.impact_ppa.api.census import geocode_to_fips

        # First call — may or may not be cached already
        geocode_to_fips(PHILLY_LAT, PHILLY_LNG)

        # Time the second call — should be near-instant if cached
        start = time.perf_counter()
        geocode_to_fips(PHILLY_LAT, PHILLY_LNG)
        elapsed = time.perf_counter() - start

        # A network call takes > 100 ms; a cache hit takes < 20 ms
        assert elapsed < 0.5, (
            f"Second geocoder call took {elapsed:.3f}s — cache may not be working"
        )

    def test_san_angelo_texas(self):
        """Second reference location from the spec example project."""
        from src.impact_ppa.api.census import geocode_to_fips
        result = geocode_to_fips(31.45, -100.45)
        assert result["state_fips"] == "48", (
            f"Expected Texas (FIPS 48), got {result['state_fips']}"
        )


# ---------------------------------------------------------------------------
# EJScreen
# ---------------------------------------------------------------------------

class TestEJScreenIntegration:

    def test_philadelphia_returns_ejscreen_data(self):
        from src.impact_ppa.api.ejscreen import fetch_ejscreen
        from src.impact_ppa.models import EJScreenData
        result = fetch_ejscreen(PHILLY_LAT, PHILLY_LNG)
        assert isinstance(result, EJScreenData)

    def test_philadelphia_pm25_is_plausible(self):
        """Philadelphia PM2.5 should be > 0 and < 20 µg/m³."""
        from src.impact_ppa.api.ejscreen import fetch_ejscreen
        result = fetch_ejscreen(PHILLY_LAT, PHILLY_LNG)
        assert result.pm25 > 0, "PM2.5 should be non-zero for Philadelphia"
        assert result.pm25 < 20, f"PM2.5 of {result.pm25} µg/m³ is implausibly high"

    def test_philadelphia_ej_index_is_percentile(self):
        """EJ index is a percentile — must be in [0, 100]."""
        from src.impact_ppa.api.ejscreen import fetch_ejscreen
        result = fetch_ejscreen(PHILLY_LAT, PHILLY_LNG)
        assert 0 <= result.ej_index <= 100, (
            f"EJ index {result.ej_index} is outside the [0, 100] percentile range"
        )

    def test_philadelphia_minority_pct_is_fraction(self):
        """EJScreen returns pct_minority as a fraction (0-1)."""
        from src.impact_ppa.api.ejscreen import fetch_ejscreen
        result = fetch_ejscreen(PHILLY_LAT, PHILLY_LNG)
        assert 0 <= result.pct_minority <= 1, (
            f"pct_minority {result.pct_minority} should be a fraction 0-1"
        )

    def test_ejscreen_caches_result(self):
        """Second call for same location should be a cache hit."""
        import time
        from src.impact_ppa.api.ejscreen import fetch_ejscreen

        fetch_ejscreen(PHILLY_LAT, PHILLY_LNG)   # warm cache

        start = time.perf_counter()
        fetch_ejscreen(PHILLY_LAT, PHILLY_LNG)
        elapsed = time.perf_counter() - start

        assert elapsed < 0.5, (
            f"Second EJScreen call took {elapsed:.3f}s — cache may not be working"
        )


# ---------------------------------------------------------------------------
# Census ACS
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not CENSUS_KEY, reason="CENSUS_API_KEY not set")
class TestCensusACSIntegration:

    @pytest.fixture(scope="class")
    def philly_fips(self):
        from src.impact_ppa.api.census import geocode_to_fips
        return geocode_to_fips(PHILLY_LAT, PHILLY_LNG)

    def test_fetch_census_returns_census_data(self, philly_fips):
        from src.impact_ppa.api.census import fetch_census
        from src.impact_ppa.models import CensusData
        result = fetch_census(
            philly_fips["state_fips"],
            philly_fips["county_fips"],
            philly_fips["tract"],
            CENSUS_KEY,
        )
        assert isinstance(result, CensusData)

    def test_philadelphia_income_is_plausible(self, philly_fips):
        """Philadelphia median HH income should be between $10k and $300k."""
        from src.impact_ppa.api.census import fetch_census
        result = fetch_census(
            philly_fips["state_fips"],
            philly_fips["county_fips"],
            philly_fips["tract"],
            CENSUS_KEY,
        )
        assert result.median_household_income >= 10_000, (
            f"Median income ${result.median_household_income:,.0f} is suspiciously low"
        )
        assert result.median_household_income <= 300_000, (
            f"Median income ${result.median_household_income:,.0f} is suspiciously high"
        )

    def test_unemployment_rate_is_percentage(self, philly_fips):
        from src.impact_ppa.api.census import fetch_census
        result = fetch_census(
            philly_fips["state_fips"],
            philly_fips["county_fips"],
            philly_fips["tract"],
            CENSUS_KEY,
        )
        assert 0 <= result.unemployment_rate <= 100, (
            f"Unemployment rate {result.unemployment_rate} is not a percentage"
        )

    def test_population_is_positive(self, philly_fips):
        from src.impact_ppa.api.census import fetch_census
        result = fetch_census(
            philly_fips["state_fips"],
            philly_fips["county_fips"],
            philly_fips["tract"],
            CENSUS_KEY,
        )
        assert result.population > 0

    def test_tract_id_matches_geoid(self, philly_fips):
        from src.impact_ppa.api.census import fetch_census
        result = fetch_census(
            philly_fips["state_fips"],
            philly_fips["county_fips"],
            philly_fips["tract"],
            CENSUS_KEY,
        )
        expected_geoid = philly_fips["geoid"]
        assert result.tract_id == expected_geoid, (
            f"tract_id {result.tract_id!r} should match GEOID {expected_geoid!r}"
        )


# ---------------------------------------------------------------------------
# EIA (requires API key but degrades gracefully)
# ---------------------------------------------------------------------------

class TestEIAIntegration:

    def test_pennsylvania_returns_a_rate(self):
        from src.impact_ppa.api.eia import fetch_eia_rates
        result = fetch_eia_rates("Pennsylvania", api_key=EIA_KEY or "invalid")
        assert result["avg_retail_rate_cents_kwh"] > 0

    def test_source_is_api_or_fallback(self):
        from src.impact_ppa.api.eia import fetch_eia_rates
        result = fetch_eia_rates("Pennsylvania", api_key=EIA_KEY or "invalid")
        assert result["source"] in ("api", "fallback")

    def test_rate_is_plausible_range(self):
        """US retail rates are between 5 and 60 cents/kWh."""
        from src.impact_ppa.api.eia import fetch_eia_rates
        result = fetch_eia_rates("Pennsylvania", api_key=EIA_KEY or "invalid")
        rate = result["avg_retail_rate_cents_kwh"]
        assert 5 <= rate <= 60, f"Rate {rate} ¢/kWh is outside plausible US range"

    @pytest.mark.skipif(not EIA_KEY, reason="EIA_API_KEY not set")
    def test_eia_api_source_when_key_provided(self):
        from src.impact_ppa.api.eia import fetch_eia_rates
        result = fetch_eia_rates("Pennsylvania", api_key=EIA_KEY)
        assert result["source"] == "api", (
            "Expected 'api' source when a valid EIA key is provided"
        )
