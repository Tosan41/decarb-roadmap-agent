"""
Unit tests for src/api/ejscreen.py.

All tests mock the HTTP layer and the file cache so no network calls are
made and the test suite is fully deterministic.
"""

import pytest
from unittest.mock import patch, MagicMock

from src.impact_ppa.models import EJScreenData


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

def _v2_envelope(overrides=None) -> dict:
    """Build a v2 / v2.2 EJScreen response envelope (items list)."""
    indicators = {
        "RAW_E_PM25":    8.5,
        "RAW_E_OZONE":   42.0,
        "RAW_E_DSLPM":   0.55,
        "RAW_E_CANCER":  28.0,
        "RAW_E_RESP":    1.4,
        "RAW_E_PWDIS":   0.3,
        "P_PNPL_D2":     35.0,
        "P_PRMP_D2":     22.0,
        "P_PTSDF_D2":    18.0,
        "P_LDPNT_D2":    72.0,
        "P_PM25_D2":     65.0,
        "MINORPCT":      0.48,
        "LOWINCPCT":     0.32,
        "LINGISOPCT":    0.07,
        "UNDER5PCT":     0.06,
        "OVER64PCT":     0.14,
    }
    if overrides:
        indicators.update(overrides)
    return {"items": [indicators]}


def _v1_flat_envelope() -> dict:
    """Build a v1 flat EJScreen response (fields at top level)."""
    base = _v2_envelope()["items"][0]
    return base   # no "items" wrapper


# ---------------------------------------------------------------------------
# Helper: disable the file cache so tests don't touch disk
# ---------------------------------------------------------------------------

def _no_cache():
    """Context stack: cache.get always misses, cache.put is a no-op."""
    get_patch = patch("src.impact_ppa.api.ejscreen._cache.get", return_value=None)
    put_patch = patch("src.impact_ppa.api.ejscreen._cache.put")
    return get_patch, put_patch


# ---------------------------------------------------------------------------
# fetch_ejscreen — happy paths
# ---------------------------------------------------------------------------

class TestFetchEJScreenHappyPaths:

    def _call(self, response: dict, lat=39.95, lng=-75.17):
        get_p, put_p = _no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.ejscreen.time.sleep"):           # skip delay
                with patch("src.impact_ppa.api.ejscreen._http_get", return_value=response):
                    from src.impact_ppa.api.ejscreen import fetch_ejscreen
                    return fetch_ejscreen(lat, lng)

    def test_returns_ejscreen_data_type(self):
        result = self._call(_v2_envelope())
        assert isinstance(result, EJScreenData)

    def test_parses_pm25_from_v2_envelope(self):
        result = self._call(_v2_envelope())
        assert result.pm25 == pytest.approx(8.5)

    def test_parses_ozone(self):
        result = self._call(_v2_envelope())
        assert result.ozone == pytest.approx(42.0)

    def test_parses_diesel_pm(self):
        result = self._call(_v2_envelope())
        assert result.diesel_pm == pytest.approx(0.55)

    def test_parses_air_toxics_cancer(self):
        result = self._call(_v2_envelope())
        assert result.air_toxics_cancer == pytest.approx(28.0)

    def test_parses_air_toxics_resp(self):
        result = self._call(_v2_envelope())
        assert result.air_toxics_resp == pytest.approx(1.4)

    def test_parses_wastewater(self):
        result = self._call(_v2_envelope())
        assert result.wastewater == pytest.approx(0.3)

    def test_parses_proximity_superfund(self):
        result = self._call(_v2_envelope())
        assert result.proximity_superfund == pytest.approx(35.0)

    def test_parses_proximity_rmp(self):
        result = self._call(_v2_envelope())
        assert result.proximity_rmp == pytest.approx(22.0)

    def test_parses_proximity_hazwaste(self):
        result = self._call(_v2_envelope())
        assert result.proximity_hazwaste == pytest.approx(18.0)

    def test_parses_ej_index(self):
        result = self._call(_v2_envelope())
        assert result.ej_index == pytest.approx(72.0)

    def test_parses_pollution_burden(self):
        result = self._call(_v2_envelope())
        assert result.pollution_burden == pytest.approx(65.0)

    def test_parses_pct_minority(self):
        result = self._call(_v2_envelope())
        assert result.pct_minority == pytest.approx(0.48)

    def test_parses_pct_low_income(self):
        result = self._call(_v2_envelope())
        assert result.pct_low_income == pytest.approx(0.32)

    def test_parses_pct_linguistically_isolated(self):
        result = self._call(_v2_envelope())
        assert result.pct_linguistically_isolated == pytest.approx(0.07)

    def test_parses_pct_under_5(self):
        result = self._call(_v2_envelope())
        assert result.pct_under_5 == pytest.approx(0.06)

    def test_parses_pct_over_64(self):
        result = self._call(_v2_envelope())
        assert result.pct_over_64 == pytest.approx(0.14)

    def test_parses_v1_flat_envelope(self):
        """v1 response: all fields at the top level, no 'items' key."""
        result = self._call(_v1_flat_envelope())
        assert result.pm25 == pytest.approx(8.5)
        assert result.ej_index == pytest.approx(72.0)

    def test_parses_nested_dict_fallback(self):
        """Last-resort: fields buried under an arbitrary wrapper key."""
        nested = {"results": _v1_flat_envelope()}
        result = self._call(nested)
        assert result.pm25 == pytest.approx(8.5)


# ---------------------------------------------------------------------------
# Field alias fallback (old field names)
# ---------------------------------------------------------------------------

class TestFieldAliasFallback:

    def _call_with_fields(self, fields: dict):
        get_p, put_p = _no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                with patch("src.impact_ppa.api.ejscreen._http_get", return_value={"items": [fields]}):
                    from src.impact_ppa.api.ejscreen import fetch_ejscreen
                    return fetch_ejscreen(39.95, -75.17)

    def test_proximity_superfund_falls_back_to_p_pnpl(self):
        # _D2 suffix absent — old field name
        fields = {**_v2_envelope()["items"][0], "P_PNPL": 40.0}
        del fields["P_PNPL_D2"]
        result = self._call_with_fields(fields)
        assert result.proximity_superfund == pytest.approx(40.0)

    def test_ej_index_falls_back_to_p_ldpnt(self):
        fields = {**_v2_envelope()["items"][0], "P_LDPNT": 55.0}
        del fields["P_LDPNT_D2"]
        result = self._call_with_fields(fields)
        assert result.ej_index == pytest.approx(55.0)

    def test_wastewater_falls_back_to_rsei_air(self):
        fields = {**_v2_envelope()["items"][0]}
        del fields["RAW_E_PWDIS"]
        fields["RAW_E_RSEI_AIR"] = 1.1
        result = self._call_with_fields(fields)
        assert result.wastewater == pytest.approx(1.1)


# ---------------------------------------------------------------------------
# Missing / malformed fields
# ---------------------------------------------------------------------------

class TestMissingFields:

    def _call(self, response: dict):
        get_p, put_p = _no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                with patch("src.impact_ppa.api.ejscreen._http_get", return_value=response):
                    from src.impact_ppa.api.ejscreen import fetch_ejscreen
                    return fetch_ejscreen(39.95, -75.17)

    def test_missing_field_defaults_to_zero(self):
        env = _v2_envelope()
        del env["items"][0]["RAW_E_PM25"]
        result = self._call(env)
        assert result.pm25 == 0.0

    def test_null_field_defaults_to_zero(self):
        env = _v2_envelope({"RAW_E_OZONE": None})
        result = self._call(env)
        assert result.ozone == 0.0

    def test_string_field_value_defaults_to_zero(self):
        env = _v2_envelope({"RAW_E_DSLPM": "N/A"})
        result = self._call(env)
        assert result.diesel_pm == 0.0

    def test_completely_empty_items_list_returns_zero_data(self):
        result = self._call({"items": [{}]})
        assert result.pm25 == 0.0
        assert result.ej_index == 0.0


# ---------------------------------------------------------------------------
# Error conditions
# ---------------------------------------------------------------------------

class TestErrorConditions:

    def _call(self, response: dict):
        get_p, put_p = _no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                with patch("src.impact_ppa.api.ejscreen._http_get", return_value=response):
                    from src.impact_ppa.api.ejscreen import fetch_ejscreen
                    return fetch_ejscreen(39.95, -75.17)

    def test_empty_response_raises_value_error(self):
        with pytest.raises(ValueError, match="empty response"):
            self._call({})

    def test_none_response_raises_value_error(self):
        get_p, put_p = _no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                with patch("src.impact_ppa.api.ejscreen._http_get", return_value=None):
                    from src.impact_ppa.api.ejscreen import fetch_ejscreen
                    with pytest.raises(ValueError):
                        fetch_ejscreen(39.95, -75.17)

    def test_http_error_propagates(self):
        import requests
        get_p, put_p = _no_cache()
        with get_p, put_p:
            with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                err = requests.exceptions.HTTPError(response=MagicMock(status_code=404))
                with patch("src.impact_ppa.api.ejscreen._http_get", side_effect=err):
                    from src.impact_ppa.api.ejscreen import fetch_ejscreen
                    with pytest.raises(requests.exceptions.HTTPError):
                        fetch_ejscreen(39.95, -75.17)


# ---------------------------------------------------------------------------
# File-cache integration
# ---------------------------------------------------------------------------

class TestCacheIntegration:

    def test_cache_hit_skips_http(self):
        cached_indicators = _v2_envelope()["items"][0]
        with patch("src.impact_ppa.api.ejscreen._cache.get", return_value=cached_indicators):
            with patch("src.impact_ppa.api.ejscreen._http_get") as mock_http:
                with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                    from src.impact_ppa.api.ejscreen import fetch_ejscreen
                    result = fetch_ejscreen(39.95, -75.17)
        mock_http.assert_not_called()
        assert result.pm25 == pytest.approx(8.5)

    def test_cache_miss_writes_to_cache(self):
        with patch("src.impact_ppa.api.ejscreen._cache.get", return_value=None):
            with patch("src.impact_ppa.api.ejscreen._cache.put") as mock_put:
                with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                    with patch("src.impact_ppa.api.ejscreen._http_get", return_value=_v2_envelope()):
                        from src.impact_ppa.api.ejscreen import fetch_ejscreen
                        fetch_ejscreen(39.95, -75.17)
        mock_put.assert_called_once()

    def test_cache_key_includes_buffer_distance(self):
        """Different buffer_miles → different cache keys → two put() calls."""
        put_calls = []
        with patch("src.impact_ppa.api.ejscreen._cache.get", return_value=None):
            with patch("src.impact_ppa.api.ejscreen._cache.put", side_effect=lambda *a, **k: put_calls.append(a)):
                with patch("src.impact_ppa.api.ejscreen.time.sleep"):
                    with patch("src.impact_ppa.api.ejscreen._http_get", return_value=_v2_envelope()):
                        from src.impact_ppa.api.ejscreen import fetch_ejscreen
                        fetch_ejscreen(39.95, -75.17, buffer_miles=1.0)
                        fetch_ejscreen(39.95, -75.17, buffer_miles=3.0)

        keys = [call[1] for call in put_calls]   # identifier is 2nd arg to put()
        assert keys[0] != keys[1], "Different buffer_miles must produce different cache keys"
