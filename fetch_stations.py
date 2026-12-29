#!/usr/bin/env python3
"""Build stations.json (police / fire / EMS scanner feeds) for the iOS app.

Sources (both are open directories):
  1. radio-browser.info   - public-domain data, free for commercial apps
  2. dir.xiph.org         - the public Icecast directory
  3. extra_feeds.json     - optional, your own feeds (see load_extra_feeds)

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
from concurrent.futures import ThreadPoolExecutor

# ---------------------------------------------------------------- settings
OUTPUT_FILE = "stations.json"
EXTRA_FEEDS_FILE = "extra_feeds.json"
MAX_FEEDS = 300          # was 50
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
               "law enforcement", "nypd", "lapd", "chp", "cpd", r"p\.?d")
FIRE = words("fire", "firefighters?", "fdny", "lafd", r"f\.?d", "ems", "rescue", "ambulance", "paramedics?")
AIR = words("atc", "air traffic", "tower", "approach")
GENERAL = words("dispatch", "scanner", "public safety", "911", "emergency services")

# Enough on its own to call a station a scanner feed.
STRONG = words("police", "sheriff'?s?", "troopers?", "state patrol", "highway patrol",
               "law enforcement", "nypd", "lapd", "fdny", "lafd", "chp", "dispatch", "scanner",
               "public safety", "ems", "air traffic", "fire (?:dept|department|rescue|district|dispatch|and|&)",
               "(?:county|city|volunteer) fire", "fire/(?:ems|rescue)", "fire & (?:ems|rescue)")
SCANNER_TAG = words("scanner", "police", "dispatch", "public safety", "sheriff", "emergency", "ems",
                    "first responders?", "atc")

MUSIC = words("music", "hits", "jazz", "hip ?hop", "rap", "sports", "podcast", "comedy", "oldies",
              "gospel", "top 40", "r&b", "indie", "dance", "edm", "reggae", "lounge", "chill",
              "live365", "iheart", "npr", "bbc", "smooth", "acoustic", "beats", "dj", "techno",
              "the police", "ambient", "ministries", "ministry", "church", "exclusive radio", "exclusively", "worship", "80s", "90s", "talk radio")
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
    if STRONG.search(name):
        return True
    if AMBIGUOUS.search(name):
        return False
    if SCANNER_TAG.search(tags):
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


def find_metro(name):
    hits = [v for k, v in BUSY_METROS.items() if re.search(rf"\b{re.escape(k)}(?!\w)", name, re.IGNORECASE)]
    return max(hits, key=lambda v: v[2]) if hits else None


def locate(name, raw_state, country):
    """Return (state, city, activity score)."""
    raw = (raw_state or "").strip()
    if country == "CA":
        state = CA_PROVINCES.get(raw.upper()) or find_state(raw, CA_PROVINCES) or find_state(name, CA_PROVINCES)
        return state or "Canada", "", 0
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
    return city if state == NATIONAL else f"{city}, {state}"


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
    # A bare "Police Scanner" tells the listener nothing, so add the state.
    if state != NATIONAL and re.fullmatch(r"(?:(?:live|police|fire|ems|scanner|dispatch|radio|and|&|/)\s*)+", name, re.I):
        name = f"{state} {name}"
    return name


def category(name, tags):
    for text in (name, tags):
        police, fire = POLICE.search(text), FIRE.search(text)
        if police and fire:
            return "Police & Fire"
        if police:
            return "Police"
        if fire:
            return "Fire & EMS"
        if AIR.search(text):
            return "Air Traffic"
        if GENERAL.search(text):
            return "Public Safety"
    return "Public Safety"


# ---------------------------------------------------------------- sources
def http_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def make_station(name, url, tags="", raw_state="", country="", votes=0, bitrate=0, station_id=None):
    name = clean_name(name)
    state, city, activity = locate(name, raw_state, country)
    shown = clean_name(name, state)
    score = activity + min(votes, 100) + (20 if STRONG.search(name) else 0)
    return {
        "id": station_id or hashlib.md5(url.encode()).hexdigest(),
        "name": shown,
        "state": state,
        "city": subtitle(shown, city, state),
        "category": category(name, tags),
        "tags": tags,
        "listeners": max(votes, 1),   # directory votes, same meaning as before
        "streamUrl": url,
        "isLive": True,
        "_score": score,
    }


RB_FALLBACK = ["de1.api.radio-browser.info", "fi1.api.radio-browser.info", "all.api.radio-browser.info"]
RB_TAGS = ["scanner", "police", "police scanner", "dispatch", "public safety", "fire", "fire department",
           "ems", "emergency", "sheriff", "first responders", "law enforcement", "atc"]
RB_NAMES = ["police", "dispatch", "sheriff", "scanner", "fire", "ems", "rescue", "public safety",
            "state patrol", "highway patrol", "state police", "county fire", "911"]


def radio_browser_hosts():
    try:
        servers = json.loads(http_get("https://all.api.radio-browser.info/json/servers", 10))
        found = sorted({s["name"] for s in servers if s.get("name", "").endswith(".api.radio-browser.info")})
    except Exception:
        found = []
    return found + [h for h in RB_FALLBACK if h not in found]


def from_radio_browser(stats):
    hosts = radio_browser_hosts()
    for field, value in [("tag", t) for t in RB_TAGS] + [("name", n) for n in RB_NAMES]:
        query = urllib.parse.urlencode({field: value, "hidebroken": "true", "order": "votes",
                                        "reverse": "true", "limit": "1000"})
        for host in list(hosts):
            try:
                items = json.loads(http_get(f"https://{host}/json/stations/search?{query}"))
            except Exception as error:
                print(f"  {host} failed ({error})", file=sys.stderr)
                hosts.remove(host)          # do not wait on a dead server again
                continue
            for item in items:
                country = (item.get("countrycode") or "").upper()
                if country not in ("US", "CA", ""):
                    continue
                yield {"name": (item.get("name") or "").strip(),
                       "url": (item.get("url_resolved") or item.get("url") or "").strip(),
                       "tags": item.get("tags") or "", "raw_state": item.get("state") or "",
                       "country": country, "votes": int(item.get("votes") or 0),
                       "bitrate": item.get("bitrate") or 0, "station_id": item.get("stationuuid")}
            break
        else:
            stats["errors"].append("radio-browser: no server reachable")
            return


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
                   "raw_state": item.get("state", ""), "votes": 50}


def url_key(url):
    parts = urllib.parse.urlsplit(url)
    path = "" if parts.path in ("/", "/;", ";") else parts.path.rstrip("/;")
    return f"{(parts.netloc or '').lower()}{path}?{parts.query}"


def collect(stats):
    found = {}
    for source, feeds in (("extra", load_extra_feeds), ("radio-browser", from_radio_browser), ("xiph", from_xiph)):
        for feed in feeds(stats):
            url, name = feed["url"], feed["name"]
            if not name or not url.startswith(("http://", "https://")) or url_key(url) in found:
                continue
            if source != "extra" and not is_scanner_feed(name, feed["tags"], feed.get("bitrate")):
                continue
            if is_restricted(url):
                stats["restricted"].add(url_key(url))
                continue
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
    # iOS blocks plain http by default, so use https when the server has it.
    options = ["https://" + url[7:], url] if url.startswith("http://") else [url]
    for option in options:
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


def main():
    stats = {"sources": {}, "restricted": set(), "errors": []}
    candidates = collect(stats)
    print(f"Found {len(candidates)} candidates {stats['sources']}; "
          f"skipped {len(stats['restricted'])} from networks that do not allow app use.")
    for error in stats["errors"]:
        print(f"Source problem: {error}", file=sys.stderr)

    with ThreadPoolExecutor(max_workers=HEALTH_WORKERS) as executor:
        working = [s for s in executor.map(check_health, candidates) if s]
    final = finish(working)
    print(f"{len(working)} of {len(candidates)} are sending audio now.")

    if len(final) < MIN_FEEDS_TO_SAVE:
        print(f"Only {len(final)} feeds, so {OUTPUT_FILE} was left unchanged.", file=sys.stderr)
        return 1
    temp = OUTPUT_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(final, f, indent=2, ensure_ascii=False)
    os.replace(temp, OUTPUT_FILE)
    plain = sum(s["streamUrl"].startswith("http://") for s in final)
    print(f"Saved {len(final)} feeds to {OUTPUT_FILE} ({plain} use plain http).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
