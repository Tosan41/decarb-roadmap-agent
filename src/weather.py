"""
Climate zone HDD/CDD normals and ZIP-code-to-climate-zone lookup.

HDD/CDD values are 30-year normals (base 65°F) representative of each
ASHRAE 90.1 climate zone.  ZIP prefix → climate zone mapping covers the
contiguous US, Alaska, and Hawaii.
"""

from src.models import ClimateZone

# 30-year normals (HDD65, CDD65) per ASHRAE climate zone
CLIMATE_ZONE_NORMALS: dict[ClimateZone, dict] = {
    ClimateZone.CZ_1A: {"hdd_65": 200,  "cdd_65": 4500, "label": "Very hot, humid"},
    ClimateZone.CZ_2A: {"hdd_65": 1000, "cdd_65": 2800, "label": "Hot, humid"},
    ClimateZone.CZ_2B: {"hdd_65": 800,  "cdd_65": 3200, "label": "Hot, dry"},
    ClimateZone.CZ_3A: {"hdd_65": 2000, "cdd_65": 1800, "label": "Warm, humid"},
    ClimateZone.CZ_3B: {"hdd_65": 1800, "cdd_65": 1500, "label": "Warm, dry"},
    ClimateZone.CZ_3C: {"hdd_65": 2200, "cdd_65": 200,  "label": "Warm, marine"},
    ClimateZone.CZ_4A: {"hdd_65": 4200, "cdd_65": 900,  "label": "Mixed, humid"},
    ClimateZone.CZ_4B: {"hdd_65": 3500, "cdd_65": 1100, "label": "Mixed, dry"},
    ClimateZone.CZ_4C: {"hdd_65": 4400, "cdd_65": 150,  "label": "Mixed, marine"},
    ClimateZone.CZ_5A: {"hdd_65": 6200, "cdd_65": 600,  "label": "Cool, humid"},
    ClimateZone.CZ_5B: {"hdd_65": 5800, "cdd_65": 700,  "label": "Cool, dry"},
    ClimateZone.CZ_6A: {"hdd_65": 7600, "cdd_65": 300,  "label": "Cold, humid"},
    ClimateZone.CZ_6B: {"hdd_65": 7200, "cdd_65": 350,  "label": "Cold, dry"},
    ClimateZone.CZ_7:  {"hdd_65": 9500, "cdd_65": 100,  "label": "Very cold"},
    ClimateZone.CZ_8:  {"hdd_65": 13000,"cdd_65": 0,    "label": "Subarctic/Arctic"},
}

# ZIP-code 3-digit prefix → ClimateZone
# Covers all US ZIP prefixes (000–999 meaningful ranges).
_ZIP_PREFIX_MAP: dict[str, ClimateZone] = {
    # Hawaii (CZ 1A)
    "967": ClimateZone.CZ_1A, "968": ClimateZone.CZ_1A,
    # Florida (mostly CZ 2A, south tip CZ 1A)
    "330": ClimateZone.CZ_1A, "331": ClimateZone.CZ_1A, "332": ClimateZone.CZ_1A,
    "333": ClimateZone.CZ_2A, "334": ClimateZone.CZ_2A, "335": ClimateZone.CZ_2A,
    "336": ClimateZone.CZ_2A, "337": ClimateZone.CZ_2A, "338": ClimateZone.CZ_2A,
    "339": ClimateZone.CZ_2A, "341": ClimateZone.CZ_2A, "342": ClimateZone.CZ_2A,
    "344": ClimateZone.CZ_2A, "346": ClimateZone.CZ_2A, "347": ClimateZone.CZ_2A,
    "349": ClimateZone.CZ_2A,
    # Georgia (CZ 2A south, CZ 3A north)
    "300": ClimateZone.CZ_3A, "301": ClimateZone.CZ_3A, "302": ClimateZone.CZ_3A,
    "303": ClimateZone.CZ_3A, "304": ClimateZone.CZ_3A, "305": ClimateZone.CZ_3A,
    "306": ClimateZone.CZ_3A, "307": ClimateZone.CZ_3A, "308": ClimateZone.CZ_2A,
    "309": ClimateZone.CZ_2A, "310": ClimateZone.CZ_2A, "311": ClimateZone.CZ_2A,
    "312": ClimateZone.CZ_2A, "313": ClimateZone.CZ_2A, "314": ClimateZone.CZ_2A,
    "315": ClimateZone.CZ_2A, "316": ClimateZone.CZ_2A, "317": ClimateZone.CZ_3A,
    "318": ClimateZone.CZ_2A, "319": ClimateZone.CZ_2A,
    # Alabama (CZ 2A/3A)
    "350": ClimateZone.CZ_3A, "351": ClimateZone.CZ_3A, "352": ClimateZone.CZ_3A,
    "354": ClimateZone.CZ_3A, "355": ClimateZone.CZ_3A, "356": ClimateZone.CZ_3A,
    "357": ClimateZone.CZ_3A, "358": ClimateZone.CZ_3A, "359": ClimateZone.CZ_3A,
    "360": ClimateZone.CZ_2A, "361": ClimateZone.CZ_2A, "362": ClimateZone.CZ_2A,
    "363": ClimateZone.CZ_2A, "364": ClimateZone.CZ_2A, "365": ClimateZone.CZ_2A,
    "366": ClimateZone.CZ_2A, "367": ClimateZone.CZ_2A, "368": ClimateZone.CZ_2A,
    "369": ClimateZone.CZ_2A,
    # Mississippi (CZ 2A/3A)
    "386": ClimateZone.CZ_3A, "387": ClimateZone.CZ_3A, "388": ClimateZone.CZ_3A,
    "389": ClimateZone.CZ_3A, "390": ClimateZone.CZ_2A, "391": ClimateZone.CZ_2A,
    "392": ClimateZone.CZ_2A, "393": ClimateZone.CZ_2A, "394": ClimateZone.CZ_2A,
    "395": ClimateZone.CZ_2A, "396": ClimateZone.CZ_2A, "397": ClimateZone.CZ_2A,
    # Louisiana (CZ 2A)
    "700": ClimateZone.CZ_2A, "701": ClimateZone.CZ_2A, "703": ClimateZone.CZ_2A,
    "704": ClimateZone.CZ_2A, "705": ClimateZone.CZ_2A, "706": ClimateZone.CZ_2A,
    "707": ClimateZone.CZ_2A, "708": ClimateZone.CZ_2A, "710": ClimateZone.CZ_2A,
    "711": ClimateZone.CZ_2A, "712": ClimateZone.CZ_2A, "713": ClimateZone.CZ_2A,
    "714": ClimateZone.CZ_2A,
    # Texas (CZ 2A/2B/3A/3B)
    "750": ClimateZone.CZ_3A, "751": ClimateZone.CZ_3A, "752": ClimateZone.CZ_3A,
    "753": ClimateZone.CZ_3A, "754": ClimateZone.CZ_3A, "755": ClimateZone.CZ_3A,
    "756": ClimateZone.CZ_3A, "757": ClimateZone.CZ_3A, "758": ClimateZone.CZ_3A,
    "759": ClimateZone.CZ_3A, "760": ClimateZone.CZ_3A, "761": ClimateZone.CZ_3A,
    "762": ClimateZone.CZ_3A, "763": ClimateZone.CZ_3A, "764": ClimateZone.CZ_3A,
    "765": ClimateZone.CZ_3A, "766": ClimateZone.CZ_3A, "767": ClimateZone.CZ_3A,
    "768": ClimateZone.CZ_3B, "769": ClimateZone.CZ_3B, "770": ClimateZone.CZ_2A,
    "771": ClimateZone.CZ_2A, "772": ClimateZone.CZ_2A, "773": ClimateZone.CZ_2A,
    "774": ClimateZone.CZ_2A, "775": ClimateZone.CZ_2A, "776": ClimateZone.CZ_2A,
    "777": ClimateZone.CZ_2A, "778": ClimateZone.CZ_2A, "779": ClimateZone.CZ_2A,
    "780": ClimateZone.CZ_2B, "781": ClimateZone.CZ_2B, "782": ClimateZone.CZ_2B,
    "783": ClimateZone.CZ_2B, "784": ClimateZone.CZ_2B, "785": ClimateZone.CZ_2B,
    "786": ClimateZone.CZ_2B, "787": ClimateZone.CZ_3B, "788": ClimateZone.CZ_3B,
    "789": ClimateZone.CZ_3B, "790": ClimateZone.CZ_3B, "791": ClimateZone.CZ_3B,
    "792": ClimateZone.CZ_3B, "793": ClimateZone.CZ_3B, "794": ClimateZone.CZ_3B,
    "795": ClimateZone.CZ_3B, "796": ClimateZone.CZ_3B, "797": ClimateZone.CZ_3B,
    "798": ClimateZone.CZ_3B, "799": ClimateZone.CZ_3B,
    # Arizona (CZ 2B/3B)
    "850": ClimateZone.CZ_2B, "851": ClimateZone.CZ_2B, "852": ClimateZone.CZ_2B,
    "853": ClimateZone.CZ_2B, "855": ClimateZone.CZ_2B, "856": ClimateZone.CZ_3B,
    "857": ClimateZone.CZ_3B, "859": ClimateZone.CZ_3B, "860": ClimateZone.CZ_3B,
    "863": ClimateZone.CZ_3B, "864": ClimateZone.CZ_3B, "865": ClimateZone.CZ_3B,
    # New Mexico (CZ 3B/4B)
    "870": ClimateZone.CZ_3B, "871": ClimateZone.CZ_3B, "872": ClimateZone.CZ_4B,
    "873": ClimateZone.CZ_4B, "874": ClimateZone.CZ_4B, "875": ClimateZone.CZ_3B,
    "877": ClimateZone.CZ_4B, "878": ClimateZone.CZ_4B, "879": ClimateZone.CZ_4B,
    "880": ClimateZone.CZ_3B, "881": ClimateZone.CZ_3B, "882": ClimateZone.CZ_3B,
    "883": ClimateZone.CZ_3B, "884": ClimateZone.CZ_3B,
    # California (CZ 3B/3C/4B)
    "900": ClimateZone.CZ_3B, "901": ClimateZone.CZ_3B, "902": ClimateZone.CZ_3B,
    "903": ClimateZone.CZ_3B, "904": ClimateZone.CZ_3B, "905": ClimateZone.CZ_3B,
    "906": ClimateZone.CZ_3C, "907": ClimateZone.CZ_3C, "908": ClimateZone.CZ_3C,
    "910": ClimateZone.CZ_3B, "911": ClimateZone.CZ_3B, "912": ClimateZone.CZ_3B,
    "913": ClimateZone.CZ_3B, "914": ClimateZone.CZ_3B, "915": ClimateZone.CZ_3B,
    "916": ClimateZone.CZ_3B, "917": ClimateZone.CZ_3B, "918": ClimateZone.CZ_3B,
    "919": ClimateZone.CZ_3B, "920": ClimateZone.CZ_3B, "921": ClimateZone.CZ_3B,
    "922": ClimateZone.CZ_3B, "923": ClimateZone.CZ_3B, "924": ClimateZone.CZ_3B,
    "925": ClimateZone.CZ_3B, "926": ClimateZone.CZ_3B, "927": ClimateZone.CZ_3B,
    "928": ClimateZone.CZ_3B, "930": ClimateZone.CZ_3C, "931": ClimateZone.CZ_3C,
    "932": ClimateZone.CZ_3B, "933": ClimateZone.CZ_3B, "934": ClimateZone.CZ_3C,
    "935": ClimateZone.CZ_3B, "936": ClimateZone.CZ_3B, "937": ClimateZone.CZ_3B,
    "938": ClimateZone.CZ_3B, "939": ClimateZone.CZ_3C, "940": ClimateZone.CZ_3C,
    "941": ClimateZone.CZ_3C, "942": ClimateZone.CZ_3B, "943": ClimateZone.CZ_3C,
    "944": ClimateZone.CZ_3C, "945": ClimateZone.CZ_3C, "946": ClimateZone.CZ_3C,
    "947": ClimateZone.CZ_3C, "948": ClimateZone.CZ_3C, "949": ClimateZone.CZ_3C,
    "950": ClimateZone.CZ_3C, "951": ClimateZone.CZ_3C, "952": ClimateZone.CZ_3B,
    "953": ClimateZone.CZ_3B, "954": ClimateZone.CZ_3C, "955": ClimateZone.CZ_4B,
    "956": ClimateZone.CZ_3B, "957": ClimateZone.CZ_3B, "958": ClimateZone.CZ_3B,
    "959": ClimateZone.CZ_3B, "960": ClimateZone.CZ_5B, "961": ClimateZone.CZ_5B,
    # Oregon (CZ 4C/5B)
    "970": ClimateZone.CZ_4C, "971": ClimateZone.CZ_4C, "972": ClimateZone.CZ_4C,
    "973": ClimateZone.CZ_4C, "974": ClimateZone.CZ_4C, "975": ClimateZone.CZ_4C,
    "976": ClimateZone.CZ_4C, "977": ClimateZone.CZ_5B, "978": ClimateZone.CZ_5B,
    "979": ClimateZone.CZ_5B,
    # Washington (CZ 4C/5B)
    "980": ClimateZone.CZ_4C, "981": ClimateZone.CZ_4C, "982": ClimateZone.CZ_4C,
    "983": ClimateZone.CZ_4C, "984": ClimateZone.CZ_4C, "985": ClimateZone.CZ_4C,
    "986": ClimateZone.CZ_5B, "988": ClimateZone.CZ_5B, "989": ClimateZone.CZ_5B,
    "990": ClimateZone.CZ_5B, "991": ClimateZone.CZ_5B, "992": ClimateZone.CZ_5B,
    "993": ClimateZone.CZ_5B, "994": ClimateZone.CZ_5B,
    # Alaska (CZ 7/8)
    "995": ClimateZone.CZ_7, "996": ClimateZone.CZ_7,
    "997": ClimateZone.CZ_8, "998": ClimateZone.CZ_8, "999": ClimateZone.CZ_8,
    # Idaho (CZ 5B/6B)
    "832": ClimateZone.CZ_5B, "833": ClimateZone.CZ_5B, "834": ClimateZone.CZ_5B,
    "835": ClimateZone.CZ_5B, "836": ClimateZone.CZ_5B, "837": ClimateZone.CZ_5B,
    "838": ClimateZone.CZ_6B,
    # Nevada (CZ 3B/5B)
    "889": ClimateZone.CZ_3B, "890": ClimateZone.CZ_3B, "891": ClimateZone.CZ_3B,
    "893": ClimateZone.CZ_5B, "894": ClimateZone.CZ_5B, "895": ClimateZone.CZ_5B,
    "897": ClimateZone.CZ_5B, "898": ClimateZone.CZ_5B,
    # Utah (CZ 3B/5B)
    "840": ClimateZone.CZ_5B, "841": ClimateZone.CZ_5B, "842": ClimateZone.CZ_5B,
    "843": ClimateZone.CZ_5B, "844": ClimateZone.CZ_5B, "845": ClimateZone.CZ_3B,
    "846": ClimateZone.CZ_5B, "847": ClimateZone.CZ_5B,
    # Colorado (CZ 5B)
    "800": ClimateZone.CZ_5B, "801": ClimateZone.CZ_5B, "802": ClimateZone.CZ_5B,
    "803": ClimateZone.CZ_5B, "804": ClimateZone.CZ_5B, "805": ClimateZone.CZ_5B,
    "806": ClimateZone.CZ_5B, "807": ClimateZone.CZ_5B, "808": ClimateZone.CZ_5B,
    "809": ClimateZone.CZ_5B, "810": ClimateZone.CZ_5B, "811": ClimateZone.CZ_5B,
    "812": ClimateZone.CZ_5B, "813": ClimateZone.CZ_5B, "814": ClimateZone.CZ_5B,
    "815": ClimateZone.CZ_5B, "816": ClimateZone.CZ_5B,
    # Wyoming (CZ 6B)
    "820": ClimateZone.CZ_6B, "821": ClimateZone.CZ_6B, "822": ClimateZone.CZ_6B,
    "823": ClimateZone.CZ_6B, "824": ClimateZone.CZ_6B, "825": ClimateZone.CZ_6B,
    "826": ClimateZone.CZ_6B, "827": ClimateZone.CZ_6B, "828": ClimateZone.CZ_6B,
    "829": ClimateZone.CZ_6B, "830": ClimateZone.CZ_6B, "831": ClimateZone.CZ_6B,
    # Montana (CZ 6B)
    "590": ClimateZone.CZ_6B, "591": ClimateZone.CZ_6B, "592": ClimateZone.CZ_6B,
    "593": ClimateZone.CZ_6B, "594": ClimateZone.CZ_6B, "595": ClimateZone.CZ_6B,
    "596": ClimateZone.CZ_6B, "597": ClimateZone.CZ_6B, "598": ClimateZone.CZ_6B,
    "599": ClimateZone.CZ_6B,
    # North Dakota (CZ 7)
    "580": ClimateZone.CZ_7, "581": ClimateZone.CZ_7, "582": ClimateZone.CZ_7,
    "583": ClimateZone.CZ_7, "584": ClimateZone.CZ_7, "585": ClimateZone.CZ_7,
    "586": ClimateZone.CZ_7, "587": ClimateZone.CZ_7, "588": ClimateZone.CZ_7,
    # South Dakota (CZ 6A/7)
    "570": ClimateZone.CZ_6A, "571": ClimateZone.CZ_6A, "572": ClimateZone.CZ_6A,
    "573": ClimateZone.CZ_6A, "574": ClimateZone.CZ_6A, "575": ClimateZone.CZ_6A,
    "576": ClimateZone.CZ_6A, "577": ClimateZone.CZ_7,
    # Nebraska (CZ 5A/6A)
    "680": ClimateZone.CZ_5A, "681": ClimateZone.CZ_5A, "683": ClimateZone.CZ_5A,
    "684": ClimateZone.CZ_5A, "685": ClimateZone.CZ_5A, "686": ClimateZone.CZ_6A,
    "687": ClimateZone.CZ_6A, "688": ClimateZone.CZ_6A, "689": ClimateZone.CZ_6A,
    "690": ClimateZone.CZ_6A, "691": ClimateZone.CZ_6A, "692": ClimateZone.CZ_6A,
    "693": ClimateZone.CZ_6A,
    # Kansas (CZ 4A/5A)
    "660": ClimateZone.CZ_4A, "661": ClimateZone.CZ_4A, "662": ClimateZone.CZ_4A,
    "664": ClimateZone.CZ_4A, "665": ClimateZone.CZ_4A, "666": ClimateZone.CZ_4A,
    "667": ClimateZone.CZ_4A, "668": ClimateZone.CZ_4A, "669": ClimateZone.CZ_4A,
    "670": ClimateZone.CZ_5A, "671": ClimateZone.CZ_5A, "672": ClimateZone.CZ_5A,
    "673": ClimateZone.CZ_5A, "674": ClimateZone.CZ_5A, "675": ClimateZone.CZ_5A,
    "676": ClimateZone.CZ_5A, "677": ClimateZone.CZ_5A, "678": ClimateZone.CZ_5A,
    "679": ClimateZone.CZ_5A,
    # Oklahoma (CZ 3A/4A)
    "730": ClimateZone.CZ_3A, "731": ClimateZone.CZ_3A, "734": ClimateZone.CZ_3A,
    "735": ClimateZone.CZ_3A, "736": ClimateZone.CZ_3A, "737": ClimateZone.CZ_3A,
    "738": ClimateZone.CZ_3A, "739": ClimateZone.CZ_3A, "740": ClimateZone.CZ_4A,
    "741": ClimateZone.CZ_4A, "743": ClimateZone.CZ_4A, "744": ClimateZone.CZ_4A,
    "745": ClimateZone.CZ_4A, "746": ClimateZone.CZ_4A, "747": ClimateZone.CZ_4A,
    "748": ClimateZone.CZ_4A, "749": ClimateZone.CZ_4A,
    # Missouri (CZ 4A/5A)
    "630": ClimateZone.CZ_4A, "631": ClimateZone.CZ_4A, "633": ClimateZone.CZ_4A,
    "634": ClimateZone.CZ_4A, "635": ClimateZone.CZ_4A, "636": ClimateZone.CZ_4A,
    "637": ClimateZone.CZ_4A, "638": ClimateZone.CZ_4A, "639": ClimateZone.CZ_4A,
    "640": ClimateZone.CZ_4A, "641": ClimateZone.CZ_4A, "644": ClimateZone.CZ_5A,
    "645": ClimateZone.CZ_5A, "646": ClimateZone.CZ_5A, "647": ClimateZone.CZ_5A,
    "648": ClimateZone.CZ_5A, "649": ClimateZone.CZ_5A, "650": ClimateZone.CZ_5A,
    "651": ClimateZone.CZ_5A, "652": ClimateZone.CZ_5A, "653": ClimateZone.CZ_5A,
    "654": ClimateZone.CZ_5A, "655": ClimateZone.CZ_5A, "656": ClimateZone.CZ_5A,
    "657": ClimateZone.CZ_5A, "658": ClimateZone.CZ_5A,
    # Iowa (CZ 5A/6A)
    "500": ClimateZone.CZ_5A, "501": ClimateZone.CZ_5A, "502": ClimateZone.CZ_5A,
    "503": ClimateZone.CZ_5A, "504": ClimateZone.CZ_5A, "505": ClimateZone.CZ_5A,
    "506": ClimateZone.CZ_5A, "507": ClimateZone.CZ_5A, "508": ClimateZone.CZ_5A,
    "510": ClimateZone.CZ_5A, "511": ClimateZone.CZ_5A, "512": ClimateZone.CZ_5A,
    "513": ClimateZone.CZ_5A, "514": ClimateZone.CZ_5A, "515": ClimateZone.CZ_5A,
    "516": ClimateZone.CZ_6A, "520": ClimateZone.CZ_5A, "521": ClimateZone.CZ_5A,
    "522": ClimateZone.CZ_5A, "523": ClimateZone.CZ_5A, "524": ClimateZone.CZ_5A,
    "525": ClimateZone.CZ_5A, "526": ClimateZone.CZ_6A, "527": ClimateZone.CZ_6A,
    "528": ClimateZone.CZ_6A,
    # Minnesota (CZ 6A/7)
    "550": ClimateZone.CZ_6A, "551": ClimateZone.CZ_6A, "553": ClimateZone.CZ_6A,
    "554": ClimateZone.CZ_6A, "555": ClimateZone.CZ_6A, "556": ClimateZone.CZ_6A,
    "557": ClimateZone.CZ_6A, "558": ClimateZone.CZ_6A, "559": ClimateZone.CZ_6A,
    "560": ClimateZone.CZ_6A, "561": ClimateZone.CZ_6A, "562": ClimateZone.CZ_6A,
    "563": ClimateZone.CZ_6A, "564": ClimateZone.CZ_6A, "565": ClimateZone.CZ_7,
    "566": ClimateZone.CZ_7, "567": ClimateZone.CZ_7,
    # Wisconsin (CZ 6A/7)
    "530": ClimateZone.CZ_6A, "531": ClimateZone.CZ_6A, "532": ClimateZone.CZ_6A,
    "534": ClimateZone.CZ_6A, "535": ClimateZone.CZ_6A, "537": ClimateZone.CZ_6A,
    "538": ClimateZone.CZ_6A, "539": ClimateZone.CZ_6A, "540": ClimateZone.CZ_6A,
    "541": ClimateZone.CZ_6A, "542": ClimateZone.CZ_6A, "543": ClimateZone.CZ_6A,
    "544": ClimateZone.CZ_6A, "545": ClimateZone.CZ_7, "546": ClimateZone.CZ_6A,
    "547": ClimateZone.CZ_6A, "548": ClimateZone.CZ_6A, "549": ClimateZone.CZ_6A,
    # Michigan (CZ 5A/6A/7)
    "480": ClimateZone.CZ_5A, "481": ClimateZone.CZ_5A, "482": ClimateZone.CZ_5A,
    "483": ClimateZone.CZ_5A, "484": ClimateZone.CZ_5A, "485": ClimateZone.CZ_5A,
    "486": ClimateZone.CZ_5A, "487": ClimateZone.CZ_5A, "488": ClimateZone.CZ_5A,
    "489": ClimateZone.CZ_5A, "490": ClimateZone.CZ_5A, "491": ClimateZone.CZ_5A,
    "492": ClimateZone.CZ_5A, "493": ClimateZone.CZ_5A, "494": ClimateZone.CZ_5A,
    "495": ClimateZone.CZ_5A, "496": ClimateZone.CZ_6A, "497": ClimateZone.CZ_7,
    "498": ClimateZone.CZ_7, "499": ClimateZone.CZ_7,
    # Illinois (CZ 4A/5A)
    "600": ClimateZone.CZ_5A, "601": ClimateZone.CZ_5A, "602": ClimateZone.CZ_5A,
    "603": ClimateZone.CZ_5A, "604": ClimateZone.CZ_5A, "605": ClimateZone.CZ_5A,
    "606": ClimateZone.CZ_5A, "607": ClimateZone.CZ_5A, "608": ClimateZone.CZ_5A,
    "609": ClimateZone.CZ_5A, "610": ClimateZone.CZ_5A, "611": ClimateZone.CZ_5A,
    "612": ClimateZone.CZ_4A, "613": ClimateZone.CZ_4A, "614": ClimateZone.CZ_4A,
    "615": ClimateZone.CZ_4A, "616": ClimateZone.CZ_4A, "617": ClimateZone.CZ_4A,
    "618": ClimateZone.CZ_4A, "619": ClimateZone.CZ_4A, "620": ClimateZone.CZ_4A,
    "622": ClimateZone.CZ_4A, "623": ClimateZone.CZ_4A, "624": ClimateZone.CZ_4A,
    "625": ClimateZone.CZ_4A, "626": ClimateZone.CZ_4A, "627": ClimateZone.CZ_4A,
    "628": ClimateZone.CZ_4A, "629": ClimateZone.CZ_4A,
    # Indiana (CZ 4A/5A)
    "460": ClimateZone.CZ_4A, "461": ClimateZone.CZ_4A, "462": ClimateZone.CZ_4A,
    "463": ClimateZone.CZ_4A, "464": ClimateZone.CZ_4A, "465": ClimateZone.CZ_4A,
    "466": ClimateZone.CZ_5A, "467": ClimateZone.CZ_5A, "468": ClimateZone.CZ_5A,
    "469": ClimateZone.CZ_5A, "470": ClimateZone.CZ_4A, "471": ClimateZone.CZ_4A,
    "472": ClimateZone.CZ_4A, "473": ClimateZone.CZ_4A, "474": ClimateZone.CZ_4A,
    "475": ClimateZone.CZ_4A, "476": ClimateZone.CZ_4A, "477": ClimateZone.CZ_4A,
    "478": ClimateZone.CZ_4A, "479": ClimateZone.CZ_4A,
    # Ohio (CZ 4A/5A)
    "430": ClimateZone.CZ_5A, "431": ClimateZone.CZ_5A, "432": ClimateZone.CZ_5A,
    "433": ClimateZone.CZ_5A, "434": ClimateZone.CZ_5A, "435": ClimateZone.CZ_5A,
    "436": ClimateZone.CZ_5A, "437": ClimateZone.CZ_5A, "438": ClimateZone.CZ_5A,
    "439": ClimateZone.CZ_5A, "440": ClimateZone.CZ_5A, "441": ClimateZone.CZ_5A,
    "442": ClimateZone.CZ_5A, "443": ClimateZone.CZ_5A, "444": ClimateZone.CZ_5A,
    "445": ClimateZone.CZ_5A, "446": ClimateZone.CZ_5A, "447": ClimateZone.CZ_5A,
    "448": ClimateZone.CZ_5A, "449": ClimateZone.CZ_5A, "450": ClimateZone.CZ_4A,
    "451": ClimateZone.CZ_4A, "452": ClimateZone.CZ_4A, "453": ClimateZone.CZ_4A,
    "454": ClimateZone.CZ_4A, "455": ClimateZone.CZ_4A, "456": ClimateZone.CZ_4A,
    "457": ClimateZone.CZ_4A, "458": ClimateZone.CZ_4A,
    # Kentucky (CZ 4A)
    "400": ClimateZone.CZ_4A, "401": ClimateZone.CZ_4A, "402": ClimateZone.CZ_4A,
    "403": ClimateZone.CZ_4A, "404": ClimateZone.CZ_4A, "405": ClimateZone.CZ_4A,
    "406": ClimateZone.CZ_4A, "407": ClimateZone.CZ_4A, "408": ClimateZone.CZ_4A,
    "409": ClimateZone.CZ_4A, "410": ClimateZone.CZ_4A, "411": ClimateZone.CZ_4A,
    "412": ClimateZone.CZ_4A, "413": ClimateZone.CZ_4A, "414": ClimateZone.CZ_4A,
    "415": ClimateZone.CZ_4A, "416": ClimateZone.CZ_4A, "417": ClimateZone.CZ_4A,
    "418": ClimateZone.CZ_4A,
    # Tennessee (CZ 3A/4A)
    "370": ClimateZone.CZ_4A, "371": ClimateZone.CZ_4A, "372": ClimateZone.CZ_4A,
    "373": ClimateZone.CZ_4A, "374": ClimateZone.CZ_4A, "375": ClimateZone.CZ_3A,
    "376": ClimateZone.CZ_4A, "377": ClimateZone.CZ_4A, "378": ClimateZone.CZ_4A,
    "379": ClimateZone.CZ_4A, "380": ClimateZone.CZ_3A, "381": ClimateZone.CZ_3A,
    "382": ClimateZone.CZ_3A, "383": ClimateZone.CZ_3A, "384": ClimateZone.CZ_3A,
    "385": ClimateZone.CZ_3A,
    # North Carolina (CZ 3A/4A)
    "270": ClimateZone.CZ_4A, "271": ClimateZone.CZ_4A, "272": ClimateZone.CZ_4A,
    "273": ClimateZone.CZ_4A, "274": ClimateZone.CZ_4A, "275": ClimateZone.CZ_4A,
    "276": ClimateZone.CZ_4A, "277": ClimateZone.CZ_4A, "278": ClimateZone.CZ_4A,
    "279": ClimateZone.CZ_4A, "280": ClimateZone.CZ_3A, "281": ClimateZone.CZ_3A,
    "282": ClimateZone.CZ_3A, "283": ClimateZone.CZ_3A, "284": ClimateZone.CZ_3A,
    "285": ClimateZone.CZ_3A, "286": ClimateZone.CZ_3A, "287": ClimateZone.CZ_4A,
    "288": ClimateZone.CZ_3A, "289": ClimateZone.CZ_3A,
    # South Carolina (CZ 2A/3A)
    "290": ClimateZone.CZ_3A, "291": ClimateZone.CZ_3A, "292": ClimateZone.CZ_3A,
    "293": ClimateZone.CZ_3A, "294": ClimateZone.CZ_2A, "295": ClimateZone.CZ_2A,
    "296": ClimateZone.CZ_3A, "297": ClimateZone.CZ_3A, "298": ClimateZone.CZ_3A,
    "299": ClimateZone.CZ_2A,
    # Virginia (CZ 3A/4A)
    "200": ClimateZone.CZ_4A, "201": ClimateZone.CZ_4A, "202": ClimateZone.CZ_4A,
    "203": ClimateZone.CZ_4A, "204": ClimateZone.CZ_4A, "205": ClimateZone.CZ_4A,
    "206": ClimateZone.CZ_4A, "207": ClimateZone.CZ_4A, "208": ClimateZone.CZ_4A,
    "209": ClimateZone.CZ_4A, "220": ClimateZone.CZ_4A, "221": ClimateZone.CZ_4A,
    "222": ClimateZone.CZ_4A, "223": ClimateZone.CZ_4A, "224": ClimateZone.CZ_4A,
    "225": ClimateZone.CZ_4A, "226": ClimateZone.CZ_4A, "227": ClimateZone.CZ_4A,
    "228": ClimateZone.CZ_4A, "229": ClimateZone.CZ_4A, "230": ClimateZone.CZ_3A,
    "231": ClimateZone.CZ_3A, "232": ClimateZone.CZ_3A, "233": ClimateZone.CZ_3A,
    "234": ClimateZone.CZ_3A, "235": ClimateZone.CZ_3A, "236": ClimateZone.CZ_3A,
    "237": ClimateZone.CZ_3A, "238": ClimateZone.CZ_4A, "239": ClimateZone.CZ_3A,
    "240": ClimateZone.CZ_4A, "241": ClimateZone.CZ_4A, "242": ClimateZone.CZ_4A,
    "243": ClimateZone.CZ_4A, "244": ClimateZone.CZ_4A, "245": ClimateZone.CZ_4A,
    "246": ClimateZone.CZ_4A,
    # West Virginia (CZ 4A/5A)
    "247": ClimateZone.CZ_4A, "248": ClimateZone.CZ_4A, "249": ClimateZone.CZ_4A,
    "250": ClimateZone.CZ_5A, "251": ClimateZone.CZ_5A, "252": ClimateZone.CZ_5A,
    "253": ClimateZone.CZ_5A, "254": ClimateZone.CZ_5A, "255": ClimateZone.CZ_5A,
    "256": ClimateZone.CZ_5A, "257": ClimateZone.CZ_5A, "258": ClimateZone.CZ_5A,
    "259": ClimateZone.CZ_5A, "260": ClimateZone.CZ_5A, "261": ClimateZone.CZ_5A,
    "262": ClimateZone.CZ_5A, "263": ClimateZone.CZ_4A, "264": ClimateZone.CZ_4A,
    "265": ClimateZone.CZ_4A, "266": ClimateZone.CZ_4A, "267": ClimateZone.CZ_4A,
    "268": ClimateZone.CZ_4A,
    # Maryland (CZ 4A)
    "206": ClimateZone.CZ_4A, "207": ClimateZone.CZ_4A, "208": ClimateZone.CZ_4A,
    "209": ClimateZone.CZ_4A, "210": ClimateZone.CZ_4A, "211": ClimateZone.CZ_4A,
    "212": ClimateZone.CZ_4A, "214": ClimateZone.CZ_4A, "215": ClimateZone.CZ_4A,
    "216": ClimateZone.CZ_4A, "217": ClimateZone.CZ_4A, "218": ClimateZone.CZ_4A,
    "219": ClimateZone.CZ_4A,
    # Delaware (CZ 4A)
    "197": ClimateZone.CZ_4A, "198": ClimateZone.CZ_4A, "199": ClimateZone.CZ_4A,
    # Pennsylvania (CZ 4A/5A)
    "150": ClimateZone.CZ_5A, "151": ClimateZone.CZ_5A, "152": ClimateZone.CZ_5A,
    "153": ClimateZone.CZ_5A, "154": ClimateZone.CZ_5A, "155": ClimateZone.CZ_5A,
    "156": ClimateZone.CZ_5A, "157": ClimateZone.CZ_5A, "158": ClimateZone.CZ_5A,
    "159": ClimateZone.CZ_5A, "160": ClimateZone.CZ_5A, "161": ClimateZone.CZ_5A,
    "162": ClimateZone.CZ_5A, "163": ClimateZone.CZ_5A, "164": ClimateZone.CZ_5A,
    "165": ClimateZone.CZ_5A, "166": ClimateZone.CZ_5A, "167": ClimateZone.CZ_5A,
    "168": ClimateZone.CZ_5A, "169": ClimateZone.CZ_5A, "170": ClimateZone.CZ_4A,
    "171": ClimateZone.CZ_4A, "172": ClimateZone.CZ_4A, "173": ClimateZone.CZ_4A,
    "174": ClimateZone.CZ_4A, "175": ClimateZone.CZ_4A, "176": ClimateZone.CZ_4A,
    "177": ClimateZone.CZ_4A, "178": ClimateZone.CZ_4A, "179": ClimateZone.CZ_4A,
    "180": ClimateZone.CZ_5A, "181": ClimateZone.CZ_5A, "182": ClimateZone.CZ_5A,
    "183": ClimateZone.CZ_5A, "184": ClimateZone.CZ_5A, "185": ClimateZone.CZ_5A,
    "186": ClimateZone.CZ_5A, "187": ClimateZone.CZ_5A, "188": ClimateZone.CZ_5A,
    "189": ClimateZone.CZ_5A, "190": ClimateZone.CZ_4A, "191": ClimateZone.CZ_4A,
    "192": ClimateZone.CZ_4A, "193": ClimateZone.CZ_4A, "194": ClimateZone.CZ_4A,
    "195": ClimateZone.CZ_4A, "196": ClimateZone.CZ_4A,
    # New Jersey (CZ 4A)
    "070": ClimateZone.CZ_4A, "071": ClimateZone.CZ_4A, "072": ClimateZone.CZ_4A,
    "073": ClimateZone.CZ_4A, "074": ClimateZone.CZ_4A, "075": ClimateZone.CZ_4A,
    "076": ClimateZone.CZ_4A, "077": ClimateZone.CZ_4A, "078": ClimateZone.CZ_4A,
    "079": ClimateZone.CZ_4A, "080": ClimateZone.CZ_4A, "081": ClimateZone.CZ_4A,
    "082": ClimateZone.CZ_4A, "083": ClimateZone.CZ_4A, "084": ClimateZone.CZ_4A,
    "085": ClimateZone.CZ_4A, "086": ClimateZone.CZ_4A, "087": ClimateZone.CZ_4A,
    "088": ClimateZone.CZ_4A, "089": ClimateZone.CZ_4A,
    # New York (CZ 4A/5A/6A)
    "100": ClimateZone.CZ_4A, "101": ClimateZone.CZ_4A, "102": ClimateZone.CZ_4A,
    "103": ClimateZone.CZ_4A, "104": ClimateZone.CZ_4A, "105": ClimateZone.CZ_4A,
    "106": ClimateZone.CZ_4A, "107": ClimateZone.CZ_4A, "108": ClimateZone.CZ_4A,
    "109": ClimateZone.CZ_4A, "110": ClimateZone.CZ_4A, "111": ClimateZone.CZ_4A,
    "112": ClimateZone.CZ_4A, "113": ClimateZone.CZ_4A, "114": ClimateZone.CZ_4A,
    "115": ClimateZone.CZ_4A, "116": ClimateZone.CZ_4A, "117": ClimateZone.CZ_4A,
    "118": ClimateZone.CZ_4A, "119": ClimateZone.CZ_4A, "120": ClimateZone.CZ_5A,
    "121": ClimateZone.CZ_5A, "122": ClimateZone.CZ_5A, "123": ClimateZone.CZ_5A,
    "124": ClimateZone.CZ_5A, "125": ClimateZone.CZ_5A, "126": ClimateZone.CZ_5A,
    "127": ClimateZone.CZ_5A, "128": ClimateZone.CZ_5A, "129": ClimateZone.CZ_5A,
    "130": ClimateZone.CZ_5A, "131": ClimateZone.CZ_5A, "132": ClimateZone.CZ_5A,
    "133": ClimateZone.CZ_5A, "134": ClimateZone.CZ_5A, "135": ClimateZone.CZ_5A,
    "136": ClimateZone.CZ_5A, "137": ClimateZone.CZ_5A, "138": ClimateZone.CZ_5A,
    "139": ClimateZone.CZ_5A, "140": ClimateZone.CZ_5A, "141": ClimateZone.CZ_5A,
    "142": ClimateZone.CZ_5A, "143": ClimateZone.CZ_5A, "144": ClimateZone.CZ_5A,
    "145": ClimateZone.CZ_5A, "146": ClimateZone.CZ_5A, "147": ClimateZone.CZ_5A,
    "148": ClimateZone.CZ_5A, "149": ClimateZone.CZ_6A,
    # Connecticut (CZ 5A)
    "060": ClimateZone.CZ_5A, "061": ClimateZone.CZ_5A, "062": ClimateZone.CZ_5A,
    "063": ClimateZone.CZ_5A, "064": ClimateZone.CZ_5A, "065": ClimateZone.CZ_5A,
    "066": ClimateZone.CZ_5A, "067": ClimateZone.CZ_5A, "068": ClimateZone.CZ_5A,
    "069": ClimateZone.CZ_5A,
    # Rhode Island (CZ 5A)
    "028": ClimateZone.CZ_5A, "029": ClimateZone.CZ_5A,
    # Massachusetts (CZ 5A/6A)
    "010": ClimateZone.CZ_5A, "011": ClimateZone.CZ_5A, "012": ClimateZone.CZ_5A,
    "013": ClimateZone.CZ_5A, "014": ClimateZone.CZ_5A, "015": ClimateZone.CZ_5A,
    "016": ClimateZone.CZ_5A, "017": ClimateZone.CZ_5A, "018": ClimateZone.CZ_5A,
    "019": ClimateZone.CZ_5A, "020": ClimateZone.CZ_5A, "021": ClimateZone.CZ_5A,
    "022": ClimateZone.CZ_5A, "023": ClimateZone.CZ_5A, "024": ClimateZone.CZ_5A,
    "025": ClimateZone.CZ_5A, "026": ClimateZone.CZ_5A, "027": ClimateZone.CZ_5A,
    # Vermont (CZ 6A)
    "050": ClimateZone.CZ_6A, "051": ClimateZone.CZ_6A, "052": ClimateZone.CZ_6A,
    "053": ClimateZone.CZ_6A, "054": ClimateZone.CZ_6A, "056": ClimateZone.CZ_6A,
    "057": ClimateZone.CZ_6A, "058": ClimateZone.CZ_6A, "059": ClimateZone.CZ_6A,
    # New Hampshire (CZ 6A)
    "030": ClimateZone.CZ_6A, "031": ClimateZone.CZ_6A, "032": ClimateZone.CZ_6A,
    "033": ClimateZone.CZ_6A, "034": ClimateZone.CZ_6A, "035": ClimateZone.CZ_6A,
    "036": ClimateZone.CZ_6A, "037": ClimateZone.CZ_6A, "038": ClimateZone.CZ_6A,
    # Maine (CZ 6A/7)
    "039": ClimateZone.CZ_6A, "040": ClimateZone.CZ_6A, "041": ClimateZone.CZ_6A,
    "042": ClimateZone.CZ_6A, "043": ClimateZone.CZ_6A, "044": ClimateZone.CZ_6A,
    "045": ClimateZone.CZ_6A, "046": ClimateZone.CZ_6A, "047": ClimateZone.CZ_6A,
    "048": ClimateZone.CZ_6A, "049": ClimateZone.CZ_7,
    # Arkansas (CZ 3A)
    "716": ClimateZone.CZ_3A, "717": ClimateZone.CZ_3A, "718": ClimateZone.CZ_3A,
    "719": ClimateZone.CZ_3A, "720": ClimateZone.CZ_3A, "721": ClimateZone.CZ_3A,
    "722": ClimateZone.CZ_3A, "723": ClimateZone.CZ_3A, "724": ClimateZone.CZ_3A,
    "725": ClimateZone.CZ_3A, "726": ClimateZone.CZ_3A, "727": ClimateZone.CZ_3A,
    "728": ClimateZone.CZ_3A, "729": ClimateZone.CZ_3A,
}

# Default fallback climate zone when ZIP is not found
_DEFAULT_CZ = ClimateZone.CZ_4A


def get_climate_normals(climate_zone: ClimateZone) -> dict:
    """Return {"hdd_65": ..., "cdd_65": ..., "label": ...} for a climate zone."""
    return CLIMATE_ZONE_NORMALS[climate_zone]


def zip_to_climate_zone(zip_code: str) -> ClimateZone:
    """Map a US ZIP code string to its ASHRAE 90.1 climate zone.

    Falls back to CZ_4A (mixed, humid) if the ZIP prefix is unrecognized.
    """
    prefix = zip_code.strip().zfill(5)[:3]
    return _ZIP_PREFIX_MAP.get(prefix, _DEFAULT_CZ)
