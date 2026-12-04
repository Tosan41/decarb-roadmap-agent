"""
EPA eGRID subregion lookup table (Section 3.3).

eGRID is a static dataset updated annually by EPA.
Source: https://www.epa.gov/egrid/download-data
Data year: eGRID 2022 (most recent at time of authoring).

Emission factors are in tCO2e/MWh (converted from lb/MWh ÷ 2000).
Grid loss factor is expressed as a fraction (e.g., 0.05 = 5%).
"""

# All 26 eGRID subregions with key parameters.
# ef = CO2 total output emission rate (tCO2e/MWh)
# nox = NOx annual emission rate (lb/MWh)
# so2 = SO2 annual emission rate (lb/MWh)
# coal = % generation from coal (0-100)
# gas = % generation from gas (0-100)
# re = % generation from renewables (0-100)
# loss = grid loss factor (fraction)
EGRID_SUBREGIONS: dict[str, dict] = {
    # ERCOT (Texas)
    "ERCT": {"ef": 0.388, "nox": 0.42, "so2": 0.28, "coal": 15.0, "gas": 47.0, "re": 28.0, "loss": 0.05},
    # WECC California
    "CAMX": {"ef": 0.225, "nox": 0.12, "so2": 0.03, "coal": 0.3,  "gas": 42.0, "re": 35.0, "loss": 0.08},
    # RFC West (Ohio, Indiana, Michigan)
    "RFCW": {"ef": 0.548, "nox": 0.55, "so2": 0.82, "coal": 42.0, "gas": 28.0, "re":  8.0, "loss": 0.06},
    # SERC South (Alabama, Mississippi, Tennessee)
    "SRSO": {"ef": 0.415, "nox": 0.35, "so2": 0.42, "coal": 22.0, "gas": 45.0, "re": 12.0, "loss": 0.05},
    # NYISO NYC / Westchester
    "NYCW": {"ef": 0.235, "nox": 0.15, "so2": 0.05, "coal": 0.1,  "gas": 55.0, "re": 30.0, "loss": 0.07},
    # RFC Michigan
    "RFCM": {"ef": 0.525, "nox": 0.52, "so2": 0.78, "coal": 35.0, "gas": 30.0, "re": 15.0, "loss": 0.06},
    # SERC Virginia/Carolina
    "SRVC": {"ef": 0.342, "nox": 0.28, "so2": 0.25, "coal": 10.0, "gas": 52.0, "re": 15.0, "loss": 0.05},
    # WECC Arizona/New Mexico
    "AZNM": {"ef": 0.410, "nox": 0.38, "so2": 0.18, "coal": 18.0, "gas": 38.0, "re": 22.0, "loss": 0.06},
    # RFC East (Pennsylvania, New Jersey, Maryland, Delaware)
    "RFCE": {"ef": 0.322, "nox": 0.25, "so2": 0.30, "coal":  8.0, "gas": 48.0, "re": 20.0, "loss": 0.07},
    # SERC Midwest (Illinois, Missouri)
    "SRMW": {"ef": 0.580, "nox": 0.55, "so2": 0.95, "coal": 48.0, "gas": 22.0, "re": 18.0, "loss": 0.06},
    # SERC Southeast (Georgia, Florida)
    "SRSE": {"ef": 0.392, "nox": 0.30, "so2": 0.38, "coal": 18.0, "gas": 52.0, "re": 10.0, "loss": 0.05},
    # WECC Northwest (Washington, Oregon, Idaho)
    "NWPP": {"ef": 0.198, "nox": 0.18, "so2": 0.05, "coal": 12.0, "gas": 20.0, "re": 55.0, "loss": 0.08},
    # WECC Rockies (Colorado, Utah, Wyoming)
    "RMPA": {"ef": 0.612, "nox": 0.62, "so2": 1.10, "coal": 55.0, "gas": 20.0, "re": 18.0, "loss": 0.07},
    # SPP (Kansas, Oklahoma, Arkansas, Nebraska)
    "SPNO": {"ef": 0.500, "nox": 0.48, "so2": 0.75, "coal": 35.0, "gas": 30.0, "re": 28.0, "loss": 0.06},
    "SPSO": {"ef": 0.480, "nox": 0.45, "so2": 0.70, "coal": 32.0, "gas": 35.0, "re": 25.0, "loss": 0.06},
    # MISO (Minnesota, Iowa, Wisconsin)
    "MROE": {"ef": 0.510, "nox": 0.48, "so2": 0.80, "coal": 38.0, "gas": 20.0, "re": 30.0, "loss": 0.06},
    "MROW": {"ef": 0.495, "nox": 0.46, "so2": 0.72, "coal": 36.0, "gas": 22.0, "re": 32.0, "loss": 0.06},
    # NYISO (upstate)
    "NYUP": {"ef": 0.155, "nox": 0.10, "so2": 0.03, "coal":  2.0, "gas": 28.0, "re": 55.0, "loss": 0.07},
    # ISO-NE (New England)
    "NEWE": {"ef": 0.268, "nox": 0.18, "so2": 0.08, "coal":  2.0, "gas": 48.0, "re": 32.0, "loss": 0.07},
    # SERC Tennessee Valley
    "SRTV": {"ef": 0.420, "nox": 0.32, "so2": 0.40, "coal": 22.0, "gas": 38.0, "re": 18.0, "loss": 0.05},
    # SERC Florida
    "FRCC": {"ef": 0.445, "nox": 0.35, "so2": 0.30, "coal": 12.0, "gas": 62.0, "re":  8.0, "loss": 0.05},
    # WECC Nevada
    "NVPP": {"ef": 0.350, "nox": 0.30, "so2": 0.10, "coal": 10.0, "gas": 45.0, "re": 30.0, "loss": 0.07},
    # HICC (Hawaii)
    "HIMS": {"ef": 0.790, "nox": 0.65, "so2": 1.20, "coal": 20.0, "gas":  5.0, "re": 18.0, "loss": 0.06},
    "HIOA": {"ef": 0.820, "nox": 0.70, "so2": 1.30, "coal": 22.0, "gas":  5.0, "re": 15.0, "loss": 0.06},
    # Alaska
    "AKGD": {"ef": 0.560, "nox": 0.55, "so2": 0.50, "coal": 10.0, "gas": 55.0, "re": 20.0, "loss": 0.08},
    "AKMS": {"ef": 0.650, "nox": 0.60, "so2": 0.80, "coal": 10.0, "gas": 60.0, "re": 15.0, "loss": 0.09},
}

# State name → primary eGRID subregion (simplified; multi-subregion states use dominant region)
STATE_TO_SUBREGION: dict[str, str] = {
    "Alabama": "SRSO",
    "Alaska": "AKGD",
    "Arizona": "AZNM",
    "Arkansas": "SPSO",
    "California": "CAMX",
    "Colorado": "RMPA",
    "Connecticut": "NEWE",
    "Delaware": "RFCE",
    "Florida": "FRCC",
    "Georgia": "SRSE",
    "Hawaii": "HIMS",
    "Idaho": "NWPP",
    "Illinois": "SRMW",
    "Indiana": "RFCW",
    "Iowa": "MROW",
    "Kansas": "SPNO",
    "Kentucky": "RFCW",
    "Louisiana": "SPSO",
    "Maine": "NEWE",
    "Maryland": "RFCE",
    "Massachusetts": "NEWE",
    "Michigan": "RFCM",
    "Minnesota": "MROW",
    "Mississippi": "SRSO",
    "Missouri": "SRMW",
    "Montana": "NWPP",
    "Nebraska": "SPNO",
    "Nevada": "NVPP",
    "New Hampshire": "NEWE",
    "New Jersey": "RFCE",
    "New Mexico": "AZNM",
    "New York": "NYUP",
    "North Carolina": "SRVC",
    "North Dakota": "MROW",
    "Ohio": "RFCW",
    "Oklahoma": "SPSO",
    "Oregon": "NWPP",
    "Pennsylvania": "RFCE",
    "Rhode Island": "NEWE",
    "South Carolina": "SRVC",
    "South Dakota": "MROW",
    "Tennessee": "SRTV",
    "Texas": "ERCT",
    "Utah": "RMPA",
    "Vermont": "NEWE",
    "Virginia": "SRVC",
    "Washington": "NWPP",
    "West Virginia": "RFCW",
    "Wisconsin": "MROE",
    "Wyoming": "RMPA",
}


def get_subregion_data(state: str) -> tuple[str, dict]:
    """Return (subregion_code, data_dict) for the given state name."""
    subregion = STATE_TO_SUBREGION.get(state, "RFCE")  # default to RFC East
    data = EGRID_SUBREGIONS[subregion]
    return subregion, data
