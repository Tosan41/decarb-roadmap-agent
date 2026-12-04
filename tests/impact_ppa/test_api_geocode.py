"""
Unit tests for geocode_to_fips() and fetch_census() in src/api/census.py.

All tests mock the HTTP layer and the file cache so no network calls are
made and the test suite is fully deterministic.
"""

import pytest
from unittest.mock import patch, MagicMock
from src.impact_ppa.models import CensusData


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _geocoder_response(state="48", county="113", tract="010100") -> dict:
    """Mimic the Census Geocoder JSON response."""
    return {
        "result": {
            "geographies": {
                "Census Tracts": [
                    {
                        "STATE": state,
                        "COUNTY": county,
                        "TRACT": tract,
                        "GEOID": f"{state}{county}{tract}",
                    }
                ]
            }
        }
    }


def _acs_rows(
    income="55000", pc_income="28000", unemployed="240", labour="4800",
    poverty="672", population="12000", housing="5200",
    renter="1976", no_vehicle="416",
    name="Tom Green County, Texas; Census Tract 101",
) -> list:
    """Mimic the ACS API [headers, values] pair."""
    headers = [
        "B19013_001E", "B19301_001E", "B23025_005E", "B23025_003E",
        "B17001_002E", "B01003_001E", "B25001_001E", "B25003_003E",
        "B08141_002E", "NAME", "state", "county", "tract",
    ]
    values = [
        income, pc_income, unemployed, labour,
        poverty, population, housing, renter,
        no_vehicle, name, "48", "113", "010100",
    ]
    return [headers, values]


# ---------------------------------------------------------------------------
# Shared cache-disable helpers
# ---------------------------------------------------------------------------

def _geocoder_no_cache():
    return patch("src.impact_ppa.api.census._cache.get", return_value=None), \
           patch("src.impact_ppa.api.census._cache.put")


def _acs_no_cache():
    return patch("src.impact_ppa.api.census._cache.get", return_value=None), \
           patch("src.impact_ppa.api.census._cache.put")


# ---------------------------------------------------------------------------
# geocode_to_fips
# ---------------------------------------------------------------------------

class TestGeocodeToFips:

    def _call(self, response: dict, lat=31.45, lng=-100.45) -> dict:
        get_p, put_p = _geocoder_no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.census.time.sleep"):
                with patch("src.impact_ppa.api.census._http_get", return_value=response):
                    from src.impact_ppa.api.census import geocode_to_fips
                    return geocode_to_fips(lat, lng)

    def test_returns_dict_with_required_keys(self):
        result = self._call(_geocoder_response())
        assert set(result.keys()) == {"state_fips", "county_fips", "tract", "geoid"}

    def test_parses_state_fips(self):
        result = self._call(_geocoder_response(state="06"))
        assert result["state_fips"] == "06"

    def test_parses_county_fips(self):
        result = self._call(_geocoder_response(county="037"))
        assert result["county_fips"] == "037"

    def test_parses_tract(self):
        result = self._call(_geocoder_response(tract="123456"))
        assert result["tract"] == "123456"

    def test_geoid_is_concatenation(self):
        result = self._call(_geocoder_response(state="48", county="113", tract="010100"))
        assert result["geoid"] == "48113010100"

    def test_empty_tracts_raises_value_error(self):
        empty = {"result": {"geographies": {"Census Tracts": []}}}
        with pytest.raises(ValueError, match="No census tract"):
            self._call(empty)

    def test_missing_geographies_key_raises_value_error(self):
        with pytest.raises(ValueError):
            self._call({"result": {}})

    def test_cache_hit_skips_http(self):
        cached = {"state_fips": "48", "county_fips": "113",
                  "tract": "010100", "geoid": "48113010100"}
        with patch("src.impact_ppa.api.census._cache.get", return_value=cached):
            with patch("src.impact_ppa.api.census._http_get") as mock_http:
                with patch("src.impact_ppa.api.census.time.sleep"):
                    from src.impact_ppa.api.census import geocode_to_fips
                    result = geocode_to_fips(31.45, -100.45)
        mock_http.assert_not_called()
        assert result["state_fips"] == "48"

    def test_cache_miss_writes_result(self):
        with patch("src.impact_ppa.api.census._cache.get", return_value=None):
            with patch("src.impact_ppa.api.census._cache.put") as mock_put:
                with patch("src.impact_ppa.api.census.time.sleep"):
                    with patch("src.impact_ppa.api.census._http_get", return_value=_geocoder_response()):
                        from src.impact_ppa.api.census import geocode_to_fips
                        geocode_to_fips(31.45, -100.45)
        mock_put.assert_called_once()

    def test_different_coords_call_http_independently(self):
        http_calls = []
        with patch("src.impact_ppa.api.census._cache.get", return_value=None):
            with patch("src.impact_ppa.api.census._cache.put"):
                with patch("src.impact_ppa.api.census.time.sleep"):
                    with patch("src.impact_ppa.api.census._http_get",
                               side_effect=lambda *a, **k: (
                                   http_calls.append(a), _geocoder_response()
                               )[1]):
                        from src.impact_ppa.api.census import geocode_to_fips
                        geocode_to_fips(31.45, -100.45)
                        geocode_to_fips(39.95, -75.17)
        assert len(http_calls) == 2


# ---------------------------------------------------------------------------
# fetch_census
# ---------------------------------------------------------------------------

class TestFetchCensus:

    def _call(self, rows=None) -> CensusData:
        rows = rows or _acs_rows()
        get_p, put_p = _acs_no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.census.time.sleep"):
                with patch("src.impact_ppa.api.census._http_get", return_value=rows):
                    from src.impact_ppa.api.census import fetch_census
                    return fetch_census("48", "113", "010100", api_key="test_key")

    def test_returns_census_data_type(self):
        assert isinstance(self._call(), CensusData)

    def test_median_household_income(self):
        assert self._call().median_household_income == pytest.approx(55000.0)

    def test_per_capita_income(self):
        assert self._call().per_capita_income == pytest.approx(28000.0)

    def test_unemployment_rate_calculated(self):
        # 240 / 4800 * 100 = 5.0 %
        assert self._call().unemployment_rate == pytest.approx(5.0)

    def test_poverty_rate_calculated(self):
        # 672 / 12000 * 100 = 5.6 %
        assert self._call().poverty_rate == pytest.approx(5.6)

    def test_population(self):
        assert self._call().population == 12000

    def test_pct_renter_occupied(self):
        # 1976 / 5200 * 100 ≈ 38.0 %
        assert self._call().pct_renter_occupied == pytest.approx(38.0, abs=0.1)

    def test_tract_id_is_geoid(self):
        assert self._call().tract_id == "48113010100"

    def test_county_name_included(self):
        assert "Tom Green" in self._call().county_name

    def test_empty_response_raises(self):
        get_p, put_p = _acs_no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.census.time.sleep"):
                with patch("src.impact_ppa.api.census._http_get", return_value=[["NAME"]]):
                    from src.impact_ppa.api.census import fetch_census
                    with pytest.raises(ValueError, match="No ACS data"):
                        fetch_census("48", "113", "010100", api_key="test_key")

    def test_census_suppressed_value_treated_as_zero(self):
        """Census uses -666666666 for suppressed cells; should become 0."""
        result = self._call(_acs_rows(income="-666666666"))
        assert result.median_household_income == 0.0

    def test_zero_labour_force_gives_zero_unemployment(self):
        result = self._call(_acs_rows(labour="0", unemployed="0"))
        assert result.unemployment_rate == 0.0

    def test_cache_hit_skips_http(self):
        cached_rows = _acs_rows()
        with patch("src.impact_ppa.api.census._cache.get", return_value=cached_rows):
            with patch("src.impact_ppa.api.census._http_get") as mock_http:
                with patch("src.impact_ppa.api.census.time.sleep"):
                    from src.impact_ppa.api.census import fetch_census
                    fetch_census("48", "113", "010100", api_key="test_key")
        mock_http.assert_not_called()

    def test_cache_miss_writes_rows(self):
        with patch("src.impact_ppa.api.census._cache.get", return_value=None):
            with patch("src.impact_ppa.api.census._cache.put") as mock_put:
                with patch("src.impact_ppa.api.census.time.sleep"):
                    with patch("src.impact_ppa.api.census._http_get", return_value=_acs_rows()):
                        from src.impact_ppa.api.census import fetch_census
                        fetch_census("48", "113", "010100", api_key="test_key")
        mock_put.assert_called_once()
