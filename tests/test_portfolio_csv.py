"""US portfolio CSV parser — normalisation and per-row error reporting."""

from pathlib import Path

from src.models import BudgetTier, BuildingType, ClimateZone
from src.portfolio_csv import load_portfolio_file, parse_portfolio_csv

SAMPLE = Path(__file__).parent.parent / "examples" / "sample_portfolio.csv"
HEADER = "name,type,state,zip,area_sf,elec_kwh,gas_therms\n"


def parse(body: str, header: str = HEADER):
    return parse_portfolio_csv(header + body)


class TestSample:
    def test_sample_loads_cleanly(self):
        r = load_portfolio_file(str(SAMPLE))
        assert not r.errors and len(r.buildings) == 5

    def test_leading_zero_zip_restored(self):
        r = load_portfolio_file(str(SAMPLE))
        nj = next(b for b in r.buildings if b.state == "New Jersey")
        assert nj.zip_code == "08540"


class TestNormalisation:
    def test_state_codes_and_case(self):
        r = parse("A,office,pa,19103,50000,800000,1000\nB,Office,NY,10001,50000,800000,1000\n")
        assert [b.state for b in r.buildings] == ["Pennsylvania", "New York"]
        assert r.buildings[1].building_type == BuildingType.OFFICE

    def test_dc_is_supported(self):
        from src.egrid import STATE_TO_SUBREGION
        r = parse("A,office,DC,20001,50000,800000,1000\n")
        assert r.buildings[0].state == "District of Columbia"
        assert STATE_TO_SUBREGION["District of Columbia"] == "RFCE"

    def test_climate_zone_from_zip_when_missing(self):
        r = parse("A,office,PA,19103,50000,800000,1000\n")
        assert r.buildings[0].climate_zone == ClimateZone.CZ_4A

    def test_lighting_and_hvac_match_model_vocabulary(self):
        r = parse("A,office,PA,19103,50000,800000,1000,led,rtu\n",
                  header=HEADER.strip() + ",lighting,hvac_type\n")
        assert r.buildings[0].lighting_type == "LED"     # the model checks exactly "LED"
        assert r.buildings[0].hvac_type == "RTU"

    def test_thousands_separators_and_dollar_signs(self):
        r = parse('A,office,PA,19103,"150,000","2,400,000",45000,$0.12\n',
                  header=HEADER.strip() + ",elec_rate\n")
        b = r.buildings[0]
        assert b.gross_area_sf == 150_000 and b.electricity_kwh == 2_400_000 and b.electricity_rate == 0.12

    def test_semicolon_cp1252(self):
        text = "name;type;state;zip;area_sf;elec_kwh\nCafé;restaurant;TX;75201;4000;90000\n"
        r = parse_portfolio_csv(text.encode("cp1252"))
        assert not r.errors and r.buildings[0].name == "Café"

    def test_gas_column_optional_with_warning(self):
        r = parse_portfolio_csv("name,type,state,zip,area_sf,elec_kwh\nA,office,PA,19103,50000,800000\n")
        assert not r.errors and r.buildings[0].natural_gas_therms == 0
        assert any("all-electric" in w for w in r.warnings)

    def test_budget_tier_applied(self):
        r = parse_portfolio_csv(HEADER + "A,office,PA,19103,50000,800000,1000\n", BudgetTier.DEEP_RETROFIT)
        assert r.buildings[0].budget_tier == BudgetTier.DEEP_RETROFIT


class TestErrors:
    def test_every_problem_reported(self):
        r = parse("A,office,PA,19103,50000,abc,1000\nB,spaceship,Pensylvania,1x,50,10,-5\n")
        msgs = [str(e) for e in r.errors]
        assert any("Row 2, elec_kwh" in m for m in msgs)
        assert any("Row 3, type" in m for m in msgs)
        assert any("Row 3, state" in m and "Pennsylvania or PA" in m for m in msgs)
        assert any("Row 3, zip" in m for m in msgs)
        assert any("Row 3, area_sf" in m for m in msgs)
        assert any("Row 3, gas_therms" in m for m in msgs)
        assert not r.buildings

    def test_valid_rows_still_returned_for_cli(self):
        r = parse("Good,office,PA,19103,50000,800000,1000\nBad,office,XX,19103,50000,800000,1000\n")
        assert [b.name for b in r.buildings] == ["Good"] and len(r.errors) == 1

    def test_missing_required_column(self):
        r = parse_portfolio_csv("name,type\nA,office\n")
        assert "missing required column" in str(r.errors[0]) and not r.buildings

    def test_duplicate_names(self):
        r = parse("A,office,PA,19103,50000,800000,1000\na,office,PA,19103,50000,800000,1000\n")
        assert any("duplicate" in str(e) for e in r.errors)


class TestZipLookup:
    def test_unknown_zip_prefix_flagged_not_defaulted(self):
        r = parse("A,office,PA,191,50000,800000,1000\n")        # → 00191, no such prefix
        assert any("Row 2, zip" in str(e) and "climate-zone table" in str(e) for e in r.errors)

    def test_explicit_climate_zone_overrides_lookup(self):
        r = parse("A,office,PA,191,50000,800000,1000,5A\n", header=HEADER.strip() + ",climate_zone\n")
        assert not r.errors and r.buildings[0].climate_zone == ClimateZone.CZ_5A
