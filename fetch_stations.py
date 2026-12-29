#!/usr/bin/env python3
"""Build the scanner feed list for the iOS app (worldwide).

Writes:
  api.json         - the file the app loads: stations + Browse + Events + Clips
  stations.json    - the same stations as a plain list (for older app versions)
  first_seen.json  - when each feed first appeared (keep it: "Newest" uses it)
Reads, if present:
  extra_feeds.json - your own feeds
  events.json      - extra events you publish by hand (see load_events)
Nearby: the app sorts stations by distance from the user, using lat / lon.

Sources:
  1. scanbc.com           - volunteer police / fire / airport scanners in British Columbia
  2. weatherradio.org     - open API with NOAA Weather Radio streams
  3. SEED_FEEDS           - independent streams, used only when they are on air
  4. radio-browser.info   - public-domain directory, free for commercial apps
  5. dir.xiph.org         - the public Icecast directory
Events: National Weather Service, NIFC and BC Wildfire Service, San Francisco open data.
Clips:  Internet Archive recordings under CC BY, CC BY-ND or public domain (see CLIPS).

Run:  python3 fetch_stations.py
Only the Python standard library is needed.
"""
import hashlib
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from math import asin, cos, radians, sin, sqrt
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------- settings
OUTPUT_FILE = "stations.json"
API_FILE = "api.json"
EVENTS_FILE = "events.json"
FIRST_SEEN_FILE = "first_seen.json"
EXTRA_FEEDS_FILE = "extra_feeds.json"
MAX_FEEDS = 1000         # was 50
TOP_LIST_SIZE = 50       # length of Popular and Newest
MIN_FEEDS_TO_SAVE = 5    # below this, keep the old stations.json
HEALTH_WORKERS = 30
HEALTH_TIMEOUT = 8
USER_AGENT = "USPoliceScannerApp/2.0"
PLAYER_AGENT = "AppleCoreMedia/1.0.0.20A362 (iPhone; U; CPU OS 16_0 like Mac OS X)"

# These networks do not allow their live streams in other apps, so directory
# entries that point to them are skipped.
#   Broadcastify: https://support.broadcastify.com/hc/en-us/articles/204740425
#   LiveATC:      https://liveatc.net/legal
RESTRICTED_HOSTS = ("broadcastify.com", "broadcastify.cdnstream1.com", "bcfy.io",
                    "radioreference.com", "liveatc.net")

# wxradio.org carries about 129 NOAA Weather Radio streams, but does not allow
# harvesting them without permission. Ask at https://wxradio.us/addstream.php and
# set this to True only after they say yes.
WXRADIO_PERMISSION = False
if not WXRADIO_PERMISSION:
    RESTRICTED_HOSTS += ("wxradio.org",)

NATIONAL = "USA / National"

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}
CA_PROVINCES = {
    "ON": "Ontario", "QC": "Quebec", "BC": "British Columbia", "AB": "Alberta",
    "MB": "Manitoba", "SK": "Saskatchewan", "NS": "Nova Scotia",
    "NB": "New Brunswick", "NL": "Newfoundland and Labrador",
    "PE": "Prince Edward Island",
}

# keyword: (city shown in the app, state, activity score)
BUSY_METROS = {
    "new york": ("New York City", "New York", 100), "nypd": ("New York City", "New York", 100),
    "fdny": ("New York City", "New York", 100), "brooklyn": ("Brooklyn", "New York", 95),
    "bronx": ("Bronx", "New York", 95), "queens": ("Queens", "New York", 95),
    "manhattan": ("Manhattan", "New York", 95), "buffalo": ("Buffalo", "New York", 80),
    "los angeles": ("Los Angeles", "California", 100), "lapd": ("Los Angeles", "California", 100),
    "lafd": ("Los Angeles", "California", 100), "san francisco": ("San Francisco", "California", 95),
    "sf": ("San Francisco", "California", 95),
    "san diego": ("San Diego", "California", 90), "chp": ("", "California", 90),
    "oakland": ("Oakland", "California", 85), "sacramento": ("Sacramento", "California", 80),
    "fresno": ("Fresno", "California", 80), "chicago": ("Chicago", "Illinois", 100),
    "cook county": ("Cook County", "Illinois", 90), "houston": ("Houston", "Texas", 95),
    "dallas": ("Dallas", "Texas", 95), "austin": ("Austin", "Texas", 90),
    "san antonio": ("San Antonio", "Texas", 90), "fort worth": ("Fort Worth", "Texas", 85),
    "miami": ("Miami", "Florida", 95), "orlando": ("Orlando", "Florida", 90),
    "tampa": ("Tampa", "Florida", 90), "jacksonville": ("Jacksonville", "Florida", 85),
    "broward": ("Broward County", "Florida", 85), "detroit": ("Detroit", "Michigan", 95),
    "wayne county": ("Wayne County", "Michigan", 90), "philadelphia": ("Philadelphia", "Pennsylvania", 95),
    "pittsburgh": ("Pittsburgh", "Pennsylvania", 85), "phoenix": ("Phoenix", "Arizona", 95),
    "maricopa": ("Maricopa", "Arizona", 90), "tucson": ("Tucson", "Arizona", 80),
    "seattle": ("Seattle", "Washington", 90), "king county": ("King County", "Washington", 85),
    "portland": ("Portland", "Oregon", 85), "denver": ("Denver", "Colorado", 90),
    "boston": ("Boston", "Massachusetts", 95), "atlanta": ("Atlanta", "Georgia", 95),
    "las vegas": ("Las Vegas", "Nevada", 95), "baltimore": ("Baltimore", "Maryland", 90),
    "cleveland": ("Cleveland", "Ohio", 85), "columbus": ("Columbus", "Ohio", 85),
    "cincinnati": ("Cincinnati", "Ohio", 85), "indianapolis": ("Indianapolis", "Indiana", 85),
    "milwaukee": ("Milwaukee", "Wisconsin", 85), "minneapolis": ("Minneapolis", "Minnesota", 85),
    "st. louis": ("St. Louis", "Missouri", 85), "kansas city": ("Kansas City", "Missouri", 85),
    "nashville": ("Nashville", "Tennessee", 85), "memphis": ("Memphis", "Tennessee", 85),
    "charlotte": ("Charlotte", "North Carolina", 85), "new orleans": ("New Orleans", "Louisiana", 85),
    "oklahoma city": ("Oklahoma City", "Oklahoma", 80), "jfk": ("New York City", "New York", 90),
    "lax": ("Los Angeles", "California", 90), "ord": ("Chicago", "Illinois", 90),
    "atl": ("Atlanta", "Georgia", 90), "dfw": ("Dallas", "Texas", 90),
}


def words(*items):
    return re.compile(r"\b(?:" + "|".join(items) + r")\b", re.IGNORECASE)


# ---------------------------------------------------------------- filtering
POLICE = words("police", "sheriff'?s?", "troopers?", "state patrol", "highway patrol",
               "law enforcement", "nypd", "lapd", "chp", "cpd", r"p\.?d", "politie", "polizeifunk")
FIRE = words("fire", "firefighters?", "fdny", "lafd", r"f\.?d", "ems", "rescue", "ambulance", "paramedics?",
             "feuerwehr", "brandweer", "pompiers", "p2000")
AIR = words("atc", "air traffic", "air ?band")
NWR_CALL = r"(?:K[A-Z]{2}\d{2,3}|W[A-Z]{2}\d{2,3}|WZ\d{4})"      # NOAA transmitter call signs
WEATHER = re.compile(rf"\bnoaa\b|\bnoaa weather ?radio\b|\b{NWR_CALL}\b", re.IGNORECASE)
RAIL = words("bnsf", "amtrak", "metrolink", "railroad ?radio(?:\\.net)?", "(?:railroad|railway|train|rail) scanner")
MARINE = words("marine vhf", "vhf marine", "coast guard", "marine (?:channel|scanner)")
HAM = words("ham radio", "amateur radio", "repeater")
GENERAL = words("dispatch", "scanner", "public safety", "911", "emergency services")

# Enough on its own to call a station a scanner feed.
STRONG = words("police", "sheriff'?s?", "troopers?", "state patrol", "highway patrol",
               "law enforcement", "nypd", "lapd", "fdny", "lafd", "chp", "dispatch", "scanner",
               "public safety", "ems", "air traffic", "fire (?:dept|department|rescue|district|dispatch|and|&)",
               "(?:county|city|volunteer) fire", "fire/(?:ems|rescue)", "fire & (?:ems|rescue)",
               "feuerwehr", "brandweer", "pompiers", "p2000", "politie", "polizeifunk")
SCANNER_TAG = words("scanner", "police", "dispatch", "public safety", "sheriff", "emergency", "ems",
                    "first responders?", "atc")

MUSIC = words("music", "hits", "jazz", "hip ?hop", "rap", "sports", "podcast", "comedy", "oldies",
              "gospel", "top 40", "r&b", "indie", "dance", "edm", "reggae", "lounge", "chill",
              "live365", "iheart", "npr", "bbc", "smooth", "acoustic", "beats", "dj", "techno",
              "the police", "ambient", "ministries", "ministry", "church", "exclusive radio", "exclusively", "worship", "80s", "90s", "talk", "news", "police fm", "welle",
              "old time radio", "morse code")
# Also place names (Rock County, College Station, Christian County), so these
# only count against a station whose name has no scanner term in it.
AMBIGUOUS = words("rock", "pop", "country", "christian", "classic", "soul", "blues", "metal",
                  "latin", "spanish", "house", "university", "college")
MUSIC_TAGS = words("rock", "pop", "country", "christian", "classic(?: rock)?", "soul", "blues", "metal", "latin")
FM_STATION = re.compile(r"\b\d{2,4}(?:\.\d)?\s*(?:fm|am)\b|\b(?:8[89]|9\d|10[0-7])\.\d\b", re.IGNORECASE)


def is_restricted(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in RESTRICTED_HOSTS)


def is_scanner_feed(name, tags, bitrate=0):
    if FM_STATION.search(name) or MUSIC.search(name) or MUSIC.search(tags) or MUSIC_TAGS.search(tags):
        return False
    try:
        if int(bitrate or 0) >= 192:
            return False
    except ValueError:
        pass
    if any(p.search(name) for p in (STRONG, WEATHER, RAIL, MARINE, HAM)):
        return True
    if AMBIGUOUS.search(name):
        return False
    if SCANNER_TAG.search(tags) or re.search(r"\bnoaa\b|\bham radio\b|\brepeater\b", tags, re.I):
        return True
    # A lone "fire", "rescue" or "tower" needs a place name beside it.
    weak = POLICE.search(name) or FIRE.search(name) or AIR.search(name)
    local = find_metro(name) or re.search(r"\bcounty\b", name, re.I)
    if re.search(r"\bradio\b", name, re.I):          # "Omega Fire Oregon Radio" is a church station
        return bool(weak and local)
    return bool(weak and (local or find_state(name)))


# ---------------------------------------------------------------- location
def find_state(text, table=US_STATES):
    # Longest first, so "West Virginia" is not read as "Virginia".
    for full in sorted(table.values(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(full)}\b", text, re.IGNORECASE):
            if full == "Washington" and re.search(r"washington,?\s+d\.?c\b", text, re.IGNORECASE):
                return "District of Columbia"
            return full
    for abbr, full in table.items():
        if re.search(rf"(?:,\s*|\(|\s-\s|\s){abbr}(?=\)|\s*$|\s+-|,)", text):
            return full
    return None


# Approximate map points for Nearby. Add your own places here.
PLACES = {
    "New York City": (40.71, -74.01), "Brooklyn": (40.68, -73.94), "Bronx": (40.84, -73.86),
    "Queens": (40.73, -73.79), "Manhattan": (40.78, -73.97), "Buffalo": (42.89, -78.88),
    "Los Angeles": (34.05, -118.24), "San Francisco": (37.77, -122.42), "San Diego": (32.72, -117.16),
    "Oakland": (37.80, -122.27), "Sacramento": (38.58, -121.49), "Fresno": (36.74, -119.79),
    "Chicago": (41.88, -87.63), "Cook County": (41.84, -87.82), "Houston": (29.76, -95.37),
    "Dallas": (32.78, -96.80), "Austin": (30.27, -97.74), "San Antonio": (29.42, -98.49),
    "Fort Worth": (32.76, -97.33), "Miami": (25.76, -80.19), "Orlando": (28.54, -81.38),
    "Tampa": (27.95, -82.46), "Jacksonville": (30.33, -81.66), "Broward County": (26.15, -80.45),
    "Detroit": (42.33, -83.05), "Wayne County": (42.28, -83.26), "Philadelphia": (39.95, -75.17),
    "Pittsburgh": (40.44, -80.00), "Phoenix": (33.45, -112.07), "Maricopa": (33.35, -112.49),
    "Tucson": (32.22, -110.97), "Seattle": (47.61, -122.33), "King County": (47.49, -121.83),
    "Portland": (45.52, -122.68), "Denver": (39.74, -104.99), "Boston": (42.36, -71.06),
    "Atlanta": (33.75, -84.39), "Las Vegas": (36.17, -115.14), "Baltimore": (39.29, -76.61),
    "Cleveland": (41.50, -81.69), "Columbus": (39.96, -83.00), "Cincinnati": (39.10, -84.51),
    "Indianapolis": (39.77, -86.16), "Milwaukee": (43.04, -87.91), "Minneapolis": (44.98, -93.27),
    "St. Louis": (38.63, -90.20), "Kansas City": (39.10, -94.58), "Nashville": (36.16, -86.78),
    "Memphis": (35.15, -90.05), "Charlotte": (35.23, -80.84), "New Orleans": (29.95, -90.07),
    "Oklahoma City": (35.47, -97.52), "Flagler County": (29.47, -81.29),
    "St. Johns County": (29.91, -81.41), "Volusia County": (29.06, -81.15),
    "San Mateo": (37.56, -122.32), "Santa Barbara": (34.42, -119.70), "Bay County": (43.70, -83.98),
    "Puget Sound": (47.60, -122.40), "Altoona": (40.52, -78.39), "Manassas": (38.75, -77.48),
    "Kamloops": (50.67, -120.33), "Perth": (-31.95, 115.86),
}
# Middle of each state, used when the city is not known.
STATE_POINTS = {
    "AL": (32.8, -86.8), "AK": (64.0, -152.0), "AZ": (34.3, -111.7), "AR": (34.8, -92.4), "CA": (37.2, -119.3),
    "CO": (39.0, -105.5), "CT": (41.6, -72.7), "DE": (39.0, -75.5), "FL": (28.6, -82.4), "GA": (32.6, -83.4),
    "HI": (20.3, -156.4), "ID": (44.4, -114.6), "IL": (40.0, -89.2), "IN": (39.9, -86.3), "IA": (42.1, -93.5),
    "KS": (38.5, -98.4), "KY": (37.5, -85.3), "LA": (31.0, -92.0), "ME": (45.4, -69.2), "MD": (39.0, -76.8),
    "MA": (42.2, -71.8), "MI": (44.3, -85.4), "MN": (46.3, -94.3), "MS": (32.7, -89.7), "MO": (38.4, -92.5),
    "MT": (47.0, -109.6), "NE": (41.5, -99.8), "NV": (39.3, -116.6), "NH": (43.7, -71.6), "NJ": (40.2, -74.7),
    "NM": (34.4, -106.1), "NY": (42.9, -75.5), "NC": (35.6, -79.4), "ND": (47.4, -100.5), "OH": (40.3, -82.8),
    "OK": (35.6, -97.5), "OR": (43.9, -120.6), "PA": (40.9, -77.8), "RI": (41.6, -71.5), "SC": (33.9, -80.9),
    "SD": (44.4, -100.2), "TN": (35.9, -86.4), "TX": (31.5, -99.3), "UT": (39.3, -111.7), "VT": (44.1, -72.7),
    "VA": (37.5, -78.8), "WA": (47.4, -120.4), "WV": (38.6, -80.6), "WI": (44.6, -89.9), "WY": (43.0, -107.6),
    "DC": (38.9, -77.0),
}
# Directory entries whose country or state is missing or wrong.
HOST_FIXES = {
    "railaudio2.railroadradio.net": ("US", "California"),
    "feeds.baycountyscanner.org": ("US", "Michigan"),
}


def map_point(name, city, state, geo):
    """Return (lat, lon, "exact" | "city" | "state" | None)."""
    known = PLACES.get(known_place(f"{city} {name}", state))
    if geo and geo[0] is not None and geo[1] is not None and (geo[0] or geo[1]):
        lat, lon = float(geo[0]), float(geo[1])
        # Directory points are typed by hand; ignore one far from the named place.
        if not known or (abs(lat - known[0]) < 0.75 and abs(lon - known[1]) < 1):
            return round(lat, 4), round(lon, 4), "exact"
    if known:
        return *known, "city"
    for abbr, full in US_STATES.items():
        if full == state:
            return *STATE_POINTS[abbr], "state"
    return None, None, None


def known_place(text, state):
    for place in PLACES:
        if re.search(rf"(?<!\w){re.escape(place)}(?!\w)", text, re.I):
            home = next((m[1] for m in BUSY_METROS.values() if m[0] == place), None)
            if home is None or home == state:      # Portland, Maine is not Portland, Oregon
                return place
    return None


def find_metro(name):
    hits = [v for k, v in BUSY_METROS.items() if re.search(rf"\b{re.escape(k)}(?!\w)", name, re.IGNORECASE)]
    return max(hits, key=lambda v: v[2]) if hits else None


def locate(name, raw_state, country):
    """Return (state, city, activity score)."""
    raw = (raw_state or "").strip()
    if country == "CA":
        state = CA_PROVINCES.get(raw.upper()) or find_state(raw, CA_PROVINCES) or find_state(name, CA_PROVINCES)
        return state or "Canada", "", 0
    if country not in ("US", ""):
        return raw, "", 0
    metro = find_metro(name)
    # "New York" and "Kansas City" are cities first, so ignore them as state names here.
    in_name = find_state(re.sub(r"\bkansas city\b", " ", name, flags=re.I))
    state = in_name or US_STATES.get(raw.upper()) or find_state(raw)
    if metro and state in (None, metro[1]):
        return metro[1], metro[0], metro[2]
    return state or NATIONAL, "", 0


def subtitle(name, city, state):
    county = re.search(r"((?:[A-Z][\w.'-]*\s+){1,3})County\b", name)
    if county:
        place = re.sub(r"^(?:(?:Police|Fire|EMS|Sheriff|Dispatch|Scanner|Rescue|The)\s+)+", "", county.group(1))
        if place.strip():
            city = f"{place.strip()} County"
    if not city:
        return state
    return city if state in (NATIONAL, "") else f"{city}, {state}"


# ---------------------------------------------------------------- names
KEEP_UPPER = {"NYPD", "LAPD", "FDNY", "LAFD", "CHP", "CPD", "EMS", "ATC", "JFK", "LAX", "ORD", "ATL",
              "DFW", "USA", "US", "UHF", "VHF", "P25", "II", "III", "IV", "SWAT", "NOAA", "MABAS", "DPS"}
SMALL_WORDS = {"and", "of", "the", "for", "in", "at", "to"}


def fix_case(name):
    """Re-case names typed ALL IN CAPS or all in lower case; leave others alone."""
    letters = [c for c in name if c.isalpha()]
    if not letters:
        return name
    if not (name == name.lower() or (len(letters) > 6 and sum(c.isupper() for c in letters) > 0.8 * len(letters))):
        return name

    def one(match):
        word = match.group(0)
        if word.upper() in KEEP_UPPER:
            return word.upper()
        # State codes after a comma are handled below.
        if match.start() and word.lower() in SMALL_WORDS:
            return word.lower()
        return word[:1].upper() + word[1:].lower()

    out = re.sub(r"[A-Za-z][A-Za-z0-9']*", one, name)
    return re.sub(r"(,\s*|\()([A-Za-z]{2})\b", lambda m: m.group(1) + (
        m.group(2).upper() if m.group(2).upper() in US_STATES or m.group(2).upper() in CA_PROVINCES
        else m.group(2)), out)


def clean_name(raw, state=NATIONAL):
    name = html.unescape(html.unescape(raw or ""))
    name = re.sub(r"[\x00-\x1f\u200b-\u200f\ufeff\ufffd]", " ", name)
    name = re.sub(r"https?://\S+|\bwww\.\S+", " ", name)
    if " " not in name.strip():
        name = re.sub(r"[_+]|(?<=[A-Za-z])-(?=[A-Za-z])", " ", name)
    name = name.replace("_", " ")
    name = re.sub(r"[\[(]\s*(?:mp3|aac\+?|ogg|live|online|hd|us|usa|\d+\s*k(?:bps)?)\s*[\])]", " ", name, flags=re.I)
    name = re.sub(r"\b\d+\s*kbps\b|\blive (?:audio )?(?:stream|feed)\b|\baudio feed\b", " ", name, flags=re.I)
    name = re.sub(r"^\s*[\w-]+\.(?:org|com|net)\s+-\s+", "", name, flags=re.I)      # "Site.org - Name"
    name = re.sub(r"\([^)]*(?:ad-free|transcripts?|kbps)[^)]*\)", " ", name, flags=re.I)
    name = re.sub(r"\bP25\b|\b(?:VHF|UHF)?\s*\d{3}\.\d{2,5}\b(?:\s*MHz)?", " ", name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip()
    name = fix_case(name)
    for pattern, full in ((r"\bCo\.(?=\s)", "County"), (r"\bCnty\b\.?", "County"), (r"\bDept\b\.?", "Department"),
                          (r"\bTwp\b\.?", "Township"), (r"\bP\.?D\b\.?", "Police"), (r"\bF\.?D\b\.?", "Fire"),
                          (r"\bSheriffs\b", "Sheriff's")):
        name = re.sub(pattern, full, name, flags=re.I)
    name = re.sub(r"\s*[|~*•·–—]+\s*", " - ", name)
    name = re.sub(r"\s+-(?:\s*-)+\s+", " - ", name)
    name = re.sub(r"\s+", " ", name).strip(" -,:;./|")
    call = re.fullmatch(rf"({NWR_CALL})", name)
    if call:
        name = f"NOAA Weather Radio {name}"
    # A bare "Police Scanner" tells the listener nothing, so add the state.
    if state not in (NATIONAL, "") and re.fullmatch(r"(?:(?:live|police|fire|ems|scanner|dispatch|radio|and|&|/)\s*)+", name, re.I):
        name = f"{state} {name}"
    return name


def short_name(name):
    """The app shows the county and state under the name, so drop repeats."""
    name = re.sub(r"\bCounty,? (?:%s)\b(?= \w)" % "|".join(US_STATES), "County", name)
    return re.sub(r"(?<=\b(?:EMS))\s+Scanner$|(?<=\bRescue)\s+Scanner$|(?<=\bFire)\s+Scanner$", "", name)


def category(name, tags):
    for text in (name, tags):
        police, fire = POLICE.search(text), FIRE.search(text)
        if police and fire:
            return "Police & Fire"
        if police:
            return "Police"
        if fire:
            return "Fire & EMS"
        for pattern, label in ((AIR, "Aviation"), (WEATHER, "Weather"), (RAIL, "Railroad"),
                               (MARINE, "Marine"), (HAM, "Amateur Radio"), (GENERAL, "Public Safety")):
            if pattern.search(text):
                return label
    return "Public Safety"


# ---------------------------------------------------------------- sources
def http_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def make_station(name, url, tags="", raw_state="", country="", country_name="", votes=0, clicks=0,
                 bitrate=0, geo=None, changed="", station_id=None, place="", kind="", live=None):
    fix = HOST_FIXES.get(urllib.parse.urlsplit(url).hostname or "")
    if fix:
        country, raw_state, country_name = fix[0], fix[1], ""
    name = clean_name(name)
    state, city, activity = locate(name, raw_state, country)
    if country in ("US", "") and state in US_STATES.values():
        country = "US"
    country_name = {"US": "United States", "CA": "Canada", "GB": "United Kingdom"}.get(
        country, re.sub(r"^The ", "", country_name) or "Unknown")
    state = state or country_name
    shown = short_name(clean_name(name, state))
    city = place or city or known_place(shown, state) or ""
    lat, lon, precision = map_point(shown, city, state, geo)
    popularity = votes + clicks + (live or 0)
    return {
        "id": station_id or hashlib.md5(url.encode()).hexdigest(),
        "name": shown,
        "country": country_name,
        "countryCode": country,
        "state": state,
        "city": subtitle(shown, city, state),
        "category": kind or category(name, tags),
        "tags": tags,
        "listeners": max(votes, 1),   # directory votes, same meaning as before
        "liveListeners": live,        # real count from the stream server, or null
        "popularity": popularity,     # votes, plays in the last 24 hours and live listeners
        "lat": lat,
        "lon": lon,
        "locationPrecision": precision,
        "streamUrl": url,
        "isLive": True,
        "_changed": changed,
        "_on_air": live is not None,  # the server itself reports this stream as running
        "_score": activity + min(popularity, 100) + (20 if STRONG.search(name) else 0),
    }


RB_FALLBACK = ["de1.api.radio-browser.info", "fi1.api.radio-browser.info", "all.api.radio-browser.info"]
RB_TAGS = ["scanner", "police", "police scanner", "dispatch", "public safety", "fire", "fire department",
           "ems", "emergency", "sheriff", "first responders", "law enforcement", "atc", "airband",
           "noaa", "noaa weather radio", "weather radio", "ham radio", "amateur radio", "railroad", "marine"]
RB_NAMES = ["police", "dispatch", "sheriff", "scanner", "fire", "ems", "rescue", "public safety",
            "state patrol", "highway patrol", "state police", "county fire", "911",
            "p25", "feuerwehr", "brandweer", "politie", "p2000", "pompiers", "air traffic", "noaa",
            "weather radio", "railroad", "coast guard", "vhf", "ham radio", "amateur radio", "repeater"]


def radio_browser_hosts():
    try:
        servers = json.loads(http_get("https://all.api.radio-browser.info/json/servers", 10))
        found = sorted({s["name"] for s in servers if s.get("name", "").endswith(".api.radio-browser.info")})
    except Exception:
        found = []
    return found + [h for h in RB_FALLBACK if h not in found]


def search_radio_browser(job):
    """One search; tries each server in turn. Returns None if none answers."""
    hosts, field, value = job
    query = urllib.parse.urlencode({field: value, "hidebroken": "true", "order": "votes",
                                    "reverse": "true", "limit": "1000"})
    for host in hosts:
        try:
            return json.loads(http_get(f"https://{host}/json/stations/search?{query}"))
        except Exception:
            continue
    return None


def from_radio_browser(stats):
    hosts = radio_browser_hosts()
    jobs = [(hosts, "tag", t) for t in RB_TAGS] + [(hosts, "name", n) for n in RB_NAMES]
    with ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(search_radio_browser, jobs))
    failed = sum(r is None for r in results)
    if failed:
        stats["errors"].append(f"radio-browser: {failed} of {len(jobs)} searches failed")
    for item in (i for r in results if r for i in r):
        yield {"name": (item.get("name") or "").strip(),
               "url": (item.get("url_resolved") or item.get("url") or "").strip(),
               "tags": item.get("tags") or "", "raw_state": item.get("state") or "",
               "country": (item.get("countrycode") or "").upper(),
               "country_name": item.get("country") or "",
               "votes": int(item.get("votes") or 0), "clicks": int(item.get("clickcount") or 0),
               "bitrate": item.get("bitrate") or 0, "geo": (item.get("geo_lat"), item.get("geo_long")),
               "changed": item.get("lastchangetime_iso8601") or "", "station_id": item.get("stationuuid")}


COUNTY_CODES = {}      # station id: the county codes its NOAA transmitter covers


def from_weatherradio(stats):
    """NOAA Weather Radio streams from the open API described on https://weatherradio.org"""
    try:
        sources = json.loads(http_get("https://icestats.weatherradio.org/"))["icestats"]["source"]
        sites = json.loads(http_get("https://transmitters.weatherradio.org/"))["transmitters"]
    except Exception as error:
        stats["errors"].append(f"weatherradio.org: {error}")
        return
    best = {}
    for source in sources if isinstance(sources, list) else [sources]:
        url = source.get("listenurl") or ""
        call = re.search(rf"/({NWR_CALL})[^/]*$", url)
        if not call or call[1] not in sites or "ogg" in (source.get("server_type") or ""):
            continue                                     # iOS does not play Ogg
        if call[1] not in best or source["listeners"] > best[call[1]]["listeners"]:
            best[call[1]] = source
    for call, source in best.items():
        site = sites[call]
        COUNTY_CODES[f"nwr-{call}"] = set(site.get("SAME") or [])
        yield {"name": f"NOAA Weather Radio {site['SITENAME']} ({call})", "url": source["listenurl"],
               "tags": "noaa,weather radio", "raw_state": site["SITESTATE"], "country": "US",
               "geo": (site["LAT"], site["LON"]), "place": site["SITENAME"], "kind": "Weather",
               "live": int(source["listeners"]),
               "station_id": f"nwr-{call}"}


# ScanBC (https://www.scanbc.com) is a volunteer scanner community in British Columbia.
# mount: (name, place, category, lat, lon)
SCANBC_URL = "https://icecast0.scanbc.com"
SCANBC = {
    "birken": ("Birken Area Fire", "Birken", "Fire & EMS", 50.48, -122.61),
    "crdfirepager": ("Capital Region Fire Pager", "Victoria", "Fire & EMS", 48.43, -123.37),
    "cyhc": ("Vancouver Harbour Airport", "Vancouver", "Aviation", 49.29, -123.12),
    "cyvr1_app": ("Vancouver Airport Terminal", "Richmond", "Aviation", 49.19, -123.18),
    "cyvr1_ctr": ("Vancouver Centre", "Vancouver", "Aviation", 49.19, -123.18),
    "cyvr1_gnd": ("Vancouver Airport Ground", "Richmond", "Aviation", 49.19, -123.18),
    "cyvr1_gnd_twr": ("Vancouver Airport Tower and Ground", "Richmond", "Aviation", 49.19, -123.18),
    "cyvr1_twr": ("Vancouver Airport Tower", "Richmond", "Aviation", 49.19, -123.18),
    "kamloops": ("Kamloops Fire Rescue", "Kamloops", "Fire & EMS", 50.67, -120.33),
    "kelowna": ("Kelowna Area Scanner", "Kelowna", "Public Safety", 49.89, -119.50),
    "nanaimo": ("Nanaimo Area Scanner", "Nanaimo", "Public Safety", 49.17, -123.94),
    "nelson": ("Nelson Fire and Ambulance", "Nelson", "Fire & EMS", 49.49, -117.29),
    "northok": ("North Okanagan Fire and Ambulance", "Vernon", "Fire & EMS", 50.27, -119.27),
    "quesnel": ("Quesnel Fire, Ambulance and Rescue", "Quesnel", "Fire & EMS", 52.98, -122.49),
    "southcoastvhf": ("South Coast VHF Scanner", "", "Public Safety", 49.25, -123.10),
    "summerlandfd": ("Summerland and Penticton Fire", "Summerland", "Fire & EMS", 49.60, -119.68),
    "swbcehsprov": ("BC Air Ambulance", "", "Fire & EMS", 49.25, -123.10),
    "swbcws": ("Southwest BC Wildfire", "", "Fire & EMS", 49.25, -123.10),
    "trail": ("Trail Fire, Ambulance and Rescue", "Trail", "Fire & EMS", 49.10, -117.71),
    "vernonsar": ("Vernon Search and Rescue", "Vernon", "Fire & EMS", 50.27, -119.27),
}


def from_scanbc(stats):
    """Read the server's status page; only feeds that are on air right now are listed there."""
    try:
        page = http_get(f"{SCANBC_URL}/status.xsl").decode("utf-8", "replace")
    except Exception as error:
        stats["errors"].append(f"scanbc: {error}")
        return
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    for block in re.split(r"Mount Point\s+/", text)[1:]:
        mount = block.split()[0]
        listeners = re.search(r"Current Listeners:\s*(\d+)", block)
        if mount not in SCANBC or not listeners or "audio/mpeg" not in block:
            continue
        name, place, kind, lat, lon = SCANBC[mount]
        yield {"name": name, "url": f"{SCANBC_URL}/{mount}", "tags": "scanner,scanbc",
               "raw_state": "British Columbia", "country": "CA", "country_name": "Canada",
               "geo": (lat, lon), "place": place, "kind": kind, "live": int(listeners[1]),
               "station_id": f"scanbc-{mount}"}


# Independent streams from public link lists. Not confirmed on air: the health check
# decides on every run, so dead ones never reach the app.
SEED_FEEDS = [
    # name, url, state, country, tags
    ("Polk County Sheriff Southwest", "http://audio.scancaster.net:8000/PolkCoFL", "FL", "US", "police,scanner"),
    ("Lakeland Police", "http://audio.scancaster.net:8000/LakelandPD", "FL", "US", "police,scanner"),
    ("Butler County Public Safety", "http://audio.scancaster.net:8000/ButlerCoPA", "PA", "US", "scanner"),
    ("Washington County Public Safety", "http://audio.scancaster.net:8000/WashCoDPS", "PA", "US", "scanner"),
    ("Westmoreland County Fire & EMS", "http://audio.scancaster.net:8000/WestmoCoFDEMS", "PA", "US", "fire,ems"),
    ("Kern County Police and Fire", "http://nyc05.egihosting.com:3070/listen.pls", "CA", "US", "police,fire"),
    ("Central California Fire", "http://nyc05.egihosting.com:3072/listen.pls", "CA", "US", "fire,scanner"),
    ("Kern County Sheriff", "http://nyc05.egihosting.com:3074/listen.pls", "CA", "US", "police,scanner"),
    ("Moss Vale Area Scanner", "http://s33.myradiostream.com:14502/listen.mp3", "New South Wales", "AU", "scanner"),
]


def from_seeds(stats):
    for name, url, state, country, tags in SEED_FEEDS:
        yield {"name": name, "url": url, "raw_state": state, "country": country, "tags": tags,
               "country_name": "Australia" if country == "AU" else ""}


def from_wxradio(stats):
    if not WXRADIO_PERMISSION:
        return
    try:
        sources = json.loads(http_get("https://wxradio.org/status-json.xsl"))["icestats"]["source"]
    except Exception as error:
        stats["errors"].append(f"wxradio: {error}")
        return
    for source in sources if isinstance(sources, list) else [sources]:
        mount = urllib.parse.urlsplit(source.get("listenurl", "")).path
        match = re.match(rf"/([A-Z]{{2}})-(.+?)-({NWR_CALL})$", mount)     # "-alt" copies are skipped
        if match:
            place = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", match[2].replace("_", " "))
            yield {"name": f"NOAA Weather Radio {place}, {match[1]} ({match[3]})",
                   "url": "https://wxradio.org" + mount, "tags": "noaa,weather radio",
                   "raw_state": match[1], "country": "US"}


def from_xiph(stats):
    try:
        root = ET.fromstring(http_get("https://dir.xiph.org/yp.xml", 60))
    except Exception as error:
        stats["errors"].append(f"xiph: {error}")
        return
    entries = list(root.iter("entry"))
    if not entries:
        stats["errors"].append("xiph: the directory is empty right now")
    for entry in entries:
        yield {"name": (entry.findtext("server_name") or "").strip(),
               "url": (entry.findtext("listen_url") or "").strip(),
               "tags": (entry.findtext("genre") or "").strip(), "votes": 10,
               "bitrate": entry.findtext("bitrate") or 0}


def load_extra_feeds(stats):
    """Your own feeds, or feeds whose owner gave you permission:
    [{"name": "Example County Fire", "url": "https://...", "state": "OH"}]"""
    if not os.path.exists(EXTRA_FEEDS_FILE):
        return
    with open(EXTRA_FEEDS_FILE, encoding="utf-8") as f:
        for item in json.load(f):
            yield {"name": item["name"], "url": item["url"], "tags": item.get("tags", "scanner"),
                   "raw_state": item.get("state", ""), "country": item.get("country", "US"),
                   "geo": (item.get("lat"), item.get("lon")), "votes": 50}


def url_key(url):
    parts = urllib.parse.urlsplit(url)
    path = "" if parts.path in ("/", "/;", ";") else parts.path.rstrip("/;")
    return f"{(parts.netloc or '').lower()}{path}?{parts.query}"


def collect(stats):
    found, calls = {}, set()
    for source, feeds in (("extra", load_extra_feeds), ("scanbc", from_scanbc),
                          ("weatherradio", from_weatherradio), ("independent", from_seeds),
                          ("radio-browser", from_radio_browser), ("xiph", from_xiph),
                          ("wxradio", from_wxradio)):
        for feed in feeds(stats):
            url, name = feed["url"], feed["name"]
            if not name or not url.startswith(("http://", "https://")) or url_key(url) in found:
                continue
            if source in ("radio-browser", "xiph") and not is_scanner_feed(name, feed["tags"], feed.get("bitrate")):
                continue
            if is_restricted(url):
                stats["restricted"].add(url_key(url))
                continue
            call = re.search(rf"\b{NWR_CALL}\b", name)
            if call and call[0] in calls:
                continue                                 # same NOAA transmitter from another host
            if call:
                calls.add(call[0])
            found[url_key(url)] = make_station(**feed)
            stats["sources"][source] = stats["sources"].get(source, 0) + 1
    return list(found.values())


# ---------------------------------------------------------------- health check
def probe(url, depth=0):
    """Return the playable URL if it is sending audio an iPhone can play, else None."""
    req = urllib.request.Request(url, headers={"User-Agent": PLAYER_AGENT})
    with urllib.request.urlopen(req, timeout=HEALTH_TIMEOUT) as response:
        if is_restricted(response.geturl()):
            return None
        kind = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        chunk = response.read(2048)
    text = chunk.decode("utf-8", "ignore")
    if "#EXT-X-" in text:
        return url                                   # HLS playlist
    if "mpegurl" in kind or "scpls" in kind or text.lstrip().lower().startswith(("[playlist]", "#extm3u")):
        inner = re.search(r"https?://[^\s\"']+", text)
        return probe(inner.group(0), depth + 1) if inner and depth < 2 else None
    if kind.startswith("text/") or "html" in kind or "json" in kind or "ogg" in kind or chunk[:4] == b"OggS":
        return None                                  # web page, or a format iOS does not play
    return url if len(chunk) >= 1024 else None


def check_health(station):
    url = station["streamUrl"]
    if station["_on_air"]:
        return station               # no need to load a volunteer's server again
    # iOS blocks plain http by default, so use https when the server has it.
    options = ["https://" + url[7:], url] if url.startswith("http://") else [url]
    for option in options * 2:          # try twice, so one slow answer does not drop a feed
        try:
            working = probe(option)
        except Exception:
            continue
        if working and not is_restricted(working):
            return {**station, "streamUrl": working}
    return None


def finish(stations):
    """Best first, no duplicates, no two rows with the same visible name."""
    stations = sorted(stations, key=lambda s: (-s["_score"], -s["listeners"], s["name"]))
    result, seen_urls, name_count = [], set(), {}
    for station in stations:
        key = url_key(station["streamUrl"])
        if key in seen_urls:
            continue
        seen_urls.add(key)
        station = {k: v for k, v in station.items() if not k.startswith("_")}
        label = (station["name"].lower(), station["state"])
        name_count[label] = name_count.get(label, 0) + 1
        if name_count[label] > 1:
            station["name"] += f" ({name_count[label]})"
        result.append(station)
    return result[:MAX_FEEDS]


def add_dates(stations):
    """Set addedAt from the history file, so Newest means new to this list."""
    try:
        with open(FIRST_SEEN_FILE, encoding="utf-8") as f:
            history = json.load(f)
    except FileNotFoundError:
        history = {}
    first_run, now = not history, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for station in stations:
        # The first run has no history, so start from the directory's last-edit date.
        date = history.setdefault(station["id"], (station["_changed"] if first_run else "") or now)
        station["addedAt"] = date
    return history


EVENT_TYPES = {"shooting", "wildfire", "structure_fire", "vehicle_accident", "police_activity",
               "rescue", "weather", "other"}
PAST_EVENT_DAYS = 3
MAX_PAST_EVENTS = 40
WILDFIRE_RANGE_KM = 200


def utc(moment):
    """A datetime as the text form that Swift's .iso8601 decoder accepts."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_millis(value):
    return utc(datetime.fromtimestamp(value / 1000, timezone.utc)) if value else None


def make_event(event_id, station, kind, title, started, ended=None, **extra):
    return {"id": event_id, "stationId": station["id"], "type": kind, "title": title,
            "startedAt": started, "endedAt": ended,
            "details": extra.get("details"), "area": extra.get("area"),
            "lat": extra.get("lat"), "lon": extra.get("lon"), "expiresAt": extra.get("expires"),
            "source": extra["source"], "sourceUrl": extra.get("url")}


def distance_km(lat1, lon1, lat2, lon2):
    a, b = radians(lat1), radians(lat2)
    h = sin((b - a) / 2) ** 2 + cos(a) * cos(b) * sin(radians(lon2 - lon1) / 2) ** 2
    return 12742 * asin(sqrt(h))


def nearest_station(stations, lat, lon, state):
    """The closest feed in the same state, police and fire feeds before weather ones."""
    options = []
    for s in stations:
        if s["lat"] is None or s["state"] != state:
            continue
        away = distance_km(lat, lon, s["lat"], s["lon"])
        if away <= WILDFIRE_RANGE_KM:
            options.append((s["category"] in ("Weather", "Aviation", "Railroad"), away, s["id"], s))
    return min(options)[3] if options else None


# Most urgent first. Watches, marine warnings and other alerts are left out.
WEATHER_RANK = ["Tornado Warning", "Extreme Wind Warning", "Flash Flood Warning", "Tsunami Warning",
                "Hurricane Warning", "Storm Surge Warning", "Severe Thunderstorm Warning",
                "Blizzard Warning", "Ice Storm Warning", "Fire Warning", "Evacuation Immediate",
                "Red Flag Warning", "Tropical Storm Warning", "Winter Storm Warning",
                "Extreme Heat Warning", "Extreme Cold Warning", "High Wind Warning",
                "Coastal Flood Warning", "Flood Warning"]


def alert_key(alert):
    """The same id for every update of one warning (office, type and number from its VTEC code)."""
    vtec = (alert["parameters"].get("VTEC") or [""])[0].split(".")
    year = alert["sent"][:4]
    key = "-".join(vtec[2:6] + [year]) if len(vtec) > 6 else hashlib.md5(alert["id"].encode()).hexdigest()[:16]
    return f"nws-{key.lower()}"


STILL_LISTED = set()    # ids of warnings in force, including ones not chosen for any feed


def weather_events(stations):
    """The most urgent National Weather Service warning for each feed's own counties."""
    query = urllib.parse.urlencode({"status": "actual", "severity": "Extreme,Severe"})
    data = json.loads(http_get(f"https://api.weather.gov/alerts/active?{query}"))
    alerts = [f["properties"] for f in data["features"] if f["properties"]["event"] in WEATHER_RANK]
    STILL_LISTED.update(alert_key(a) for a in alerts)
    alerts.sort(key=lambda a: (WEATHER_RANK.index(a["event"]), a["sent"]))
    events, used = [], set()
    for station in stations:
        codes = COUNTY_CODES.get(station["id"], set())
        county = re.match(r"(.+) County, ", station["city"]) if station["countryCode"] == "US" else None
        abbr = next((k for k, v in US_STATES.items() if v == station["state"]), "")
        for alert in alerts:
            local = county and re.search(rf"\b{re.escape(county[1])}, {abbr}\b", alert["areaDesc"])
            if alert_key(alert) in used or not (local or codes & set(alert["geocode"].get("SAME", []))):
                continue
            used.add(alert_key(alert))
            areas = alert["areaDesc"].split("; ")
            area = "; ".join(areas[:2]) + (f" and {len(areas) - 2} more" if len(areas) > 2 else "")
            ends = alert.get("ends") or alert.get("expires")
            events.append(make_event(
                alert_key(alert), station, "weather",
                f"{alert['event']}: {area}", utc(datetime.fromisoformat(alert["sent"])),
                details=alert.get("headline"), area=alert["areaDesc"][:300],
                expires=utc(datetime.fromisoformat(ends)) if ends else None,
                lat=station["lat"], lon=station["lon"],
                source="National Weather Service", url=alert["@id"]))
            break
    return events


def us_wildfire_events(stations):
    """Wildfires (not planned burns) reported in the last week, from NIFC open data."""
    query = urllib.parse.urlencode({
        "where": "IncidentTypeCategory='WF' AND FireOutDateTime IS NULL AND IncidentSize >= 10 "
                 "AND FireDiscoveryDateTime >= CURRENT_TIMESTAMP - INTERVAL '7' DAY",
        "outFields": "IrwinID,IncidentName,IncidentSize,PercentContained,POOCounty,POOState,"
                     "FireDiscoveryDateTime", "outSR": "4326", "f": "json"})
    data = json.loads(http_get("https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/"
                               f"WFIGS_Incident_Locations_Current/FeatureServer/0/query?{query}"))
    events = []
    for feature in data["features"]:
        fire, point = feature["attributes"], feature.get("geometry")
        state = US_STATES.get((fire["POOState"] or "")[3:])
        station = point and nearest_station(stations, point["y"], point["x"], state)
        if not station:
            continue
        name = re.sub(r"\s+fire$", "", (fire["IncidentName"] or "").strip(), flags=re.I).title()
        size = f"{fire['IncidentSize']:,.0f} acres"
        contained = fire["PercentContained"]
        events.append(make_event(
            f"fire-{fire['IrwinID'].strip('{}').lower()}", station, "wildfire",
            f"{name} Fire: {size} in {fire['POOCounty']} County, {state}",
            from_millis(fire["FireDiscoveryDateTime"]),
            details=size + (f", {contained:.0f}% contained" if contained is not None else ""),
            area=f"{fire['POOCounty']} County, {state}", lat=round(point["y"], 4), lon=round(point["x"], 4),
            source="National Interagency Fire Center", url="https://data-nifc.opendata.arcgis.com"))
    return events


def bc_wildfire_events(stations):
    """Fires that are not yet under control, from the BC Wildfire Service."""
    query = urllib.parse.urlencode({"where": "FIRE_STATUS IN ('Out of Control','Being Held')",
                                    "outFields": "*", "returnGeometry": "false", "f": "json"})
    data = json.loads(http_get("https://delivery.maps.gov.bc.ca/arcgis/rest/services/mpcm/bcgwpub/"
                               f"MapServer/502/query?{query}"))
    events = []
    for feature in data["features"]:
        fire = feature["attributes"]
        station = nearest_station(stations, fire["LATITUDE"], fire["LONGITUDE"], "British Columbia")
        if not station or (fire["CURRENT_SIZE"] or 0) < 4:
            continue
        place = fire["GEOGRAPHIC_DESCRIPTION"] or fire["FIRE_NUMBER"]
        events.append(make_event(
            f"bcfire-{fire['FIRE_NUMBER']}", station, "wildfire", f"Wildfire: {place}",
            from_millis(fire["IGNITION_DATE"]),
            details=f"{fire['CURRENT_SIZE']:,.0f} hectares, {fire['FIRE_STATUS'].lower()}", area=place,
            lat=fire["LATITUDE"], lon=fire["LONGITUDE"],
            source="BC Wildfire Service", url=fire["FIRE_URL"]))
    return events


# Only these call types are shown. Calls about health, suicide, children, missing
# people or domestic violence are never used. Titles say "Reported" because a call
# is a report, not a confirmed crime.
SF_CALLS = {
    "SHOOTING": ("shooting", "Reported shooting"),
    "SHOTS FIRED": ("shooting", "Reported shots fired"),
    "SHOT SPOTTER": ("shooting", "Gunshot sensor alert"),
    "STABBING": ("police_activity", "Reported stabbing"),
    "PERSON W/GUN": ("police_activity", "Report of a person with a gun"),
    "PERSON W/KNIFE": ("police_activity", "Report of a person with a knife"),
    "ROBBERY": ("police_activity", "Reported robbery"),
    "STRONGARM ROBBERY": ("police_activity", "Reported robbery"),
    "BURGLARY": ("police_activity", "Reported burglary"),
    "PERSON BREAKING IN": ("police_activity", "Reported break-in"),
    "EXPLOSION": ("other", "Reported explosion"),
    "FIRE": ("structure_fire", "Reported fire"),
    "INJURY VEH ACCIDENT": ("vehicle_accident", "Vehicle accident with injury"),
}


def san_francisco_events(stations):
    """Urgent police calls from San Francisco's open data (public domain, updated every 10 minutes)."""
    station = next((s for s in stations if s["city"].startswith("San Francisco") and s["category"] == "Police"), None)
    if not station:
        return []
    query = urllib.parse.urlencode({"$limit": "1000", "$order": "received_datetime DESC"})
    calls = json.loads(http_get(f"https://data.sf.gov/resource/gnap-fj3t.json?{query}"))
    pacific, now = ZoneInfo("America/Los_Angeles"), datetime.now(timezone.utc)

    def moment(text):
        return datetime.fromisoformat(text).replace(tzinfo=pacific).astimezone(timezone.utc)

    active, past = [], []
    for call in calls:
        kind = SF_CALLS.get(call.get("call_type_final_desc") or call.get("call_type_original_desc"))
        urgent = (call.get("priority_final") or call.get("priority_original")) == "A"
        if not kind or not urgent or call.get("sensitive_call") is not False:
            continue
        started = moment(call["received_datetime"])
        closed = moment(call["close_datetime"]) if call.get("close_datetime") else None
        if now - started > timedelta(hours=24) or (not closed and now - started > timedelta(hours=4)):
            continue
        area = call.get("analysis_neighborhood")       # the neighborhood only, never the corner
        event = make_event(f"sfpd-{call['id']}", station, kind[0], kind[1] + (f", {area}" if area else ""),
                           utc(started), utc(closed) if closed else None,
                           details="From a police dispatch call. Not confirmed.",
                           area=f"{area}, San Francisco" if area else "San Francisco",
                           lat=station["lat"], lon=station["lon"],
                           source="City of San Francisco", url="https://data.sf.gov/d/gnap-fj3t")
        (past if closed else active).append(event)
    return active + past[:10]


def load_events(stations):
    """Events you write yourself in events.json:
    [{"id": "e1", "stationId": "<id from stations>", "type": "vehicle_accident",
      "title": "Vehicle Accident", "startedAt": "2026-12-29T08:19:00Z", "endedAt": null}]
    An event is active until endedAt is filled in."""
    if not os.path.exists(EVENTS_FILE):
        return []
    known, events = {s["id"]: s for s in stations}, []
    with open(EVENTS_FILE, encoding="utf-8") as f:
        for item in json.load(f):
            if item["stationId"] not in known:
                print(f"Event {item['id']} skipped: its station is not in the list", file=sys.stderr)
                continue
            station = known[item["stationId"]]
            events.append(make_event(
                item["id"], station, item.get("type") if item.get("type") in EVENT_TYPES else "other",
                item["title"], item["startedAt"], item.get("endedAt"), details=item.get("details"),
                area=item.get("area"), lat=station["lat"], lon=station["lon"], source="Editor"))
    return events


EVENT_SOURCES = {"nws": weather_events, "fire": us_wildfire_events, "bcfire": bc_wildfire_events,
                 "sfpd": san_francisco_events}


def collect_events(stations, old_api):
    """Return (active, past), newest first. An event that its source stops listing becomes past."""
    now = datetime.now(timezone.utc)
    events, failed = {e["id"]: e for e in load_events(stations)}, set()
    for prefix, source in EVENT_SOURCES.items():
        try:
            events.update((e["id"], e) for e in source(stations))
        except Exception as error:
            failed.add(prefix)
            print(f"Event source problem: {prefix}: {error!r}", file=sys.stderr)

    known = {s["id"] for s in stations}
    old = old_api.get("events", {})
    for event in old.get("active", []) + old.get("past", []):
        prefix = event["id"].split("-")[0]
        if event["stationId"] not in known or prefix not in EVENT_SOURCES:
            continue
        if event["id"] in events:           # an update keeps the first start time
            events[event["id"]]["startedAt"] = min(event["startedAt"], events[event["id"]]["startedAt"])
            continue
        if prefix == "sfpd" and prefix not in failed:
            continue                        # the city may have marked the call as sensitive
        if prefix == "fire" and not event["endedAt"] and event["startedAt"] < utc(now - timedelta(days=7)):
            continue                        # too old for the list, but not necessarily out
        expired = event.get("expiresAt") and event["expiresAt"] <= utc(now)
        if not event["endedAt"] and (expired or prefix not in failed and event["id"] not in STILL_LISTED):
            event = {**event, "endedAt": event["expiresAt"] if expired else utc(now)}
        events[event["id"]] = event

    oldest = utc(now - timedelta(days=PAST_EVENT_DAYS))
    ordered = sorted(events.values(), key=lambda e: e["startedAt"], reverse=True)
    past = [e for e in ordered if e["endedAt"] and e["endedAt"] >= oldest]
    past.sort(key=lambda e: e["endedAt"], reverse=True)
    return [e for e in ordered if not e["endedAt"]], past[:MAX_PAST_EVENTS]


# Recordings on the Internet Archive whose uploader chose a license that allows use in
# an app, commercial ones too. CC BY-ND means: play the file unchanged and show the credit.
# No recording of a deadly event is included.
CC_BY, CC_BY_ND3, CC_BY_ND4 = "CC BY 3.0 US", "CC BY-ND 3.0", "CC BY-ND 4.0"
LICENSE_URLS = {
    CC_BY: "https://creativecommons.org/licenses/by/3.0/us/",
    CC_BY_ND3: "https://creativecommons.org/licenses/by-nd/3.0/",
    CC_BY_ND4: "https://creativecommons.org/licenses/by-nd/4.0/",
    "Public domain": "https://creativecommons.org/licenses/publicdomain/",
}
# archive id, file, seconds, second where the call starts, title, caption, feed name, category,
# recorded on, lat, lon, creator, license
CLIPS = [
    ("MABostonPDXmasEve201720171224174533484217472", "MA Boston PD Xmas Eve 2017 201712241745-334842-17472.mp3",
     1830, 992, "Boston Police put out a bulletin for Santa Claus", "License plate XMAS 1",
     "Boston Police", "Funny", "2017-12-24", 42.36, -71.06, "Broadcastify", CC_BY_ND3),
    ("CAMendocinoCountyVegFirePotterValley20170703175556821920214",
     "CA Mendocino County veg fire Potter Valley 2017 07 03 1755-568219-20214.mp3",
     1780, 360, "Engines and aircraft sent to a compost pile", "The wildfire that was not",
     "Mendocino County Fire", "Funny", "2017-07-03", 39.32, -123.11, "Broadcastify", CC_BY_ND3),
    ("VTStrattonFD20171212110225144324921", "VT Stratton FD 201712121102-251443-24921.mp3",
     1591, 0, "Workers set off the fire alarm", "Just a typical call",
     "Stratton Fire Department", "Funny", "2017-12-12", 43.04, -72.91, "Broadcastify", CC_BY_ND3),
    ("NyDutchessCoMultiToneSetsDcnyfire11552086437", "ny dutchess co multi tone sets dcnyfire-1-1552086437.mp3",
     81, 0, "So many tones for one announcement", "All that to cancel a training burn",
     "Dutchess County Fire", "Weird", "2019-03-08", 41.77, -73.74, "OpenMHz", CC_BY_ND4),
    ("mahyannisairportminorife20200109951am085159011522540",
     "MA Hyannis Airport minor IFE 2020 01 09 951am 0851-590115-22540.mp3",
     1896, 1123, "Small plane reports trouble in the air", "In-flight emergency at Hyannis Airport",
     "Hyannis Fire Department", "Weird", "2020-01-09", 41.67, -70.28, "Broadcastify", CC_BY_ND4),
    ("MABostonDerailAtJfkSta201906110453727757497", "MA Boston derail at jfk sta 2019 06 11 0453-727757-497.mp3",
     1898, 1330, "Red Line train comes off the tracks", "Engine 21 arrives at JFK Station",
     "Boston Fire Department", "Weird", "2019-06-11", 42.32, -71.05, "Broadcastify", CC_BY_ND4),
    ("TNLawrenceCoSouthernAccent20190518145355SoutheastSta12D5838",
     "TN Lawrence Co southern accent 2019-05-18-145355-SoutheastSta12-D5838.mp3",
     35, 0, "Station 12 gets the call", "A real 35-second fire dispatch",
     "Lawrence County Fire", "Weird", "2019-05-18", 35.24, -87.33, "Broadcastify", CC_BY_ND4),
    ("ChicagoWeatherRadioAugust17th2010", "08-17-10KZZ58NOAARadio162.525MHz.KankakeeIllinois1158CDT.mp3",
     474, 0, "When a real person read the forecast", "Live Chicago forecast from 2010",
     "NOAA Weather Radio KZZ58", "Weird", "2010-08-17", 41.12, -87.86, "The Audio Archivist", "Public domain"),
    ("PoliceChaseOctober92009OttawaCountyMichigan", "chase.mp3",
     1009, 0, "Chase after a stolen police car", "Someone took the patrol car",
     "Ottawa County Sheriff", "Intense", "2009-10-09", 42.96, -86.00, "Internet Archive user", CC_BY),
    ("MAFitchburgPDChase201701231517803746071", "MA Fitchburg PD chase 201701231517-80374-6071.mp3",
     1816, 0, "Police chase through Fitchburg", None,
     "Fitchburg Police", "Intense", "2017-01-23", 42.58, -71.80, "Broadcastify", CC_BY_ND3),
    ("CALAFDSkirballFireStart2017120606453771312846", "CA LAFD skirball fire start 201712060645-377131-2846.mp3",
     1816, 600, "First minutes of the Skirball Fire", "Brush fire in Bel Air",
     "Los Angeles Fire Department", "Intense", "2017-12-06", 34.09, -118.47, "Broadcastify", CC_BY_ND3),
    ("CASanJoseBrush2018111115383718710703", "CA San Jose brush 2018 11 11 1538-37187-10703.mp3",
     1825, 900, "Brush fire near San Jose", "Tier 2 response",
     "San Jose Fire Department", "Intense", "2018-11-11", 37.34, -121.89, "Broadcastify", CC_BY_ND4),
    ("ma-nantucket-house-explosion-2020-11-12-1047-274196-24348",
     "MA Nantucket house explosion 2020 11 12 1047-274196-24348.mp3",
     1824, 900, "House explosion on Nantucket", "An island crew on a busy day",
     "Nantucket Fire Department", "Intense", "2020-11-12", 41.28, -70.10, "Nantucket FD / Broadcastify", CC_BY_ND4),
    ("MAChelsea6thAlarm20180502141183764717295", "MA Chelsea 6th alarm 201805021411-837647-17295.mp3",
     1832, 1440, "Two engines, then six alarms", "John Street, Chelsea",
     "Chelsea Fire Department", "Intense", "2018-05-02", 42.39, -71.03, "Broadcastify", CC_BY_ND4),
    ("ma-revere-5th-alarm-146pm-edt-tape-2021-05-20-1246", "MA Revere 5th alarm 146pm EDT tape 2021 05 20 1246.mp3",
     1897, 1311, "Five-alarm fire in Revere", "First alarm on Endicott Avenue",
     "Revere Fire Department", "Intense", "2021-05-20", 42.41, -71.01, "Revere FD", CC_BY_ND4),
    ("la-new-orleans-fd-multi-alarm-2020-dec-08-1530-211273-549",
     "LA - New Orleans FD - multi alarm - 2020 Dec 08 1530-211273-549.mp3",
     1897, 0, "Sent to check on smoke, found a building on fire", "One pumper, four floors of fire",
     "New Orleans Fire Department", "Intense", "2020-12-08", 29.95, -90.07, "New Orleans / Broadcastify", CC_BY_ND4),
    ("MAWaltham20170723MassiveFire02335314926089", "MA Waltham 2017 07 23 massive fire 0233-531492-6089.mp3",
     1832, 869, "Huge overnight fire in Waltham", None,
     "Waltham Fire Department", "Intense", "2017-07-23", 42.38, -71.24, "Broadcastify", CC_BY_ND3),
    ("20170113YarmouthMAWorkingFireRadioTape", "2017 01 13 Yarmouth MA working fire radio tape.mp3",
     1831, 870, "House fire in Yarmouth", None,
     "Yarmouth Fire Department", "Intense", "2017-01-13", 41.70, -70.23, "Broadcastify", CC_BY_ND3),
    ("cagilroygasleaknov1020191110134791142631258",
     "CA Gilroy gas leak Nov 10 2019 11 10 1347-911426-31258.mp3",
     1824, 420, "Smell of gas in a Gilroy home", "Seven units on the way",
     "Stevens Creek Fire Department", "Intense", "2019-11-10", 37.01, -121.57, "Broadcastify", CC_BY_ND4),
]


def load_clips(old_api):
    """CLIPS with real play and like counts from the Internet Archive."""
    counts = {c["id"]: (c["plays"], c["likes"], c["commentCount"]) for c in old_api.get("clips", [])}
    try:
        query = urllib.parse.urlencode(
            [("q", "identifier:(" + " OR ".join(f'"{c[0]}"' for c in CLIPS) + ")"), ("rows", "200"),
             ("output", "json")] + [("fl[]", f) for f in ("identifier", "downloads", "num_favorites", "num_reviews")])
        for doc in json.loads(http_get(f"https://archive.org/advancedsearch.php?{query}"))["response"]["docs"]:
            counts[doc["identifier"]] = (int(doc.get("downloads") or 0), int(doc.get("num_favorites") or 0),
                                         int(doc.get("num_reviews") or 0))
    except Exception as error:
        print(f"Clip counts not updated: {error!r}", file=sys.stderr)

    clips = []
    for (item, file, seconds, start, title, caption, feed, kind, day, lat, lon, creator, license_name) in CLIPS:
        plays, likes, comments = counts.get(item, (0, 0, 0))
        clips.append({
            "id": item, "title": title, "stationName": feed, "lat": lat, "lon": lon, "category": kind,
            "caption": caption, "creatorName": creator, "isTopCreator": False,
            "createdAt": f"{day}T12:00:00Z",      # the recording date; the hour is not known
            "plays": plays, "likes": likes, "commentCount": comments,
            "audioUrl": f"https://archive.org/download/{item}/{urllib.parse.quote(file)}",
            "durationSeconds": seconds, "startSeconds": start,
            "license": license_name, "licenseUrl": LICENSE_URLS[license_name],
            "credit": f"{creator}, via Internet Archive, {license_name}",
            "sourceUrl": f"https://archive.org/details/{item}",
        })
    return clips


def build_api(stations, old_api):
    """One object that fills the Browse, Events and Clips tabs."""
    def ids(items):
        return [s["id"] for s in items]

    def group(items, key):
        groups = {}
        for s in items:
            groups.setdefault(s[key], []).append(s)
        return sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))

    active, past = collect_events(stations, old_api)
    current = {}
    for event in active:
        current.setdefault(event["stationId"], event)
    return {
        "version": 1,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stations": [{**s, "activeEvent": current.get(s["id"])} for s in stations],
        "browse": {
            # Police and fire come before weather.
            "popular": ids(sorted(stations, key=lambda s: (s["category"] == "Weather", -s["popularity"]))
                           [:TOP_LIST_SIZE]),
            "newest": ids(sorted(stations, key=lambda s: s["addedAt"], reverse=True)[:TOP_LIST_SIZE]),
            "byArea": [{"name": country, "count": len(items),
                        "areas": [{"name": state, "count": len(sub), "stationIds": ids(sub)}
                                  for state, sub in group(items, "state")]}
                       for country, items in group(stations, "country")],
            "byGenre": [{"name": name, "count": len(items), "stationIds": ids(items)}
                        for name, items in group(stations, "category")],
        },
        "events": {"active": active, "past": past},
        "clips": load_clips(old_api),
    }


def save_json(path, data):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def load_old_api():
    try:
        with open(API_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def without_time(api):
    return {k: v for k, v in api.items() if k != "generatedAt"}


def main():
    stats = {"sources": {}, "restricted": set(), "errors": []}
    candidates = collect(stats)
    print(f"Found {len(candidates)} candidates {stats['sources']}; "
          f"skipped {len(stats['restricted'])} from networks that do not allow app use.")
    for error in stats["errors"]:
        print(f"Source problem: {error}", file=sys.stderr)

    with ThreadPoolExecutor(max_workers=HEALTH_WORKERS) as executor:
        working = [s for s in executor.map(check_health, candidates) if s]
    history = add_dates(working)
    final = finish(working)
    print(f"{len(working)} of {len(candidates)} are sending audio now.")

    if len(final) < MIN_FEEDS_TO_SAVE:
        print(f"Only {len(final)} feeds, so {OUTPUT_FILE} was left unchanged.", file=sys.stderr)
        return 1
    old_api = load_old_api()
    api = build_api(final, old_api)          # first, so a mistake in events.json changes nothing
    save_json(FIRST_SEEN_FILE, history)
    save_json(OUTPUT_FILE, final)
    if without_time(api) != without_time(old_api):
        save_json(API_FILE, api)    # unchanged data makes no new commit
    print(f"Events: {len(api['events']['active'])} active, {len(api['events']['past'])} past. "
          f"Clips: {len(api['clips'])}.")
    plain = sum(s["streamUrl"].startswith("http://") for s in final)
    print(f"Saved {len(final)} feeds to {OUTPUT_FILE} ({plain} use plain http).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
