import json
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import re
import hashlib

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
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia"
}

# জনপ্রিয় শহর থেকে অটোমেটিক স্টেট শনাক্ত করার ম্যাপিং
CITY_TO_STATE = {
    "nypd": "New York", "fdny": "New York", "new york": "New York", "buffalo": "New York",
    "lapd": "California", "los angeles": "California", "san francisco": "California", "san diego": "California", "chp": "California", "oakland": "California",
    "chicago": "Illinois", "cpd": "Illinois", "cook county": "Illinois",
    "houston": "Texas", "dallas": "Texas", "austin": "Texas", "san antonio": "Texas",
    "miami": "Florida", "orlando": "Florida", "tampa": "Florida", "jacksonville": "Florida",
    "detroit": "Michigan", "wayne county": "Michigan",
    "philadelphia": "Pennsylvania", "pittsburgh": "Pennsylvania",
    "phoenix": "Arizona", "tucson": "Arizona",
    "seattle": "Washington", "portland": "Oregon", "denver": "Colorado",
    "boston": "Massachusetts", "atlanta": "Georgia", "las vegas": "Nevada",
    "baltimore": "Maryland", "cleveland": "Ohio", "columbus": "Ohio", "cincinnati": "Ohio",
    "indianapolis": "Indiana", "milwaukee": "Wisconsin", "minneapolis": "Minnesota",
    "st. louis": "Missouri", "kansas city": "Missouri", "nashville": "Tennessee", "memphis": "Tennessee",
    "charlotte": "North Carolina", "new orleans": "Louisiana", "oklahoma city": "Oklahoma"
}

STRICT_SCANNER_KEYWORDS = [
    "police", "dispatch", "sheriff", "scanner", "public safety",
    "state patrol", "highway patrol", "trooper", "fire", "ems",
    "nypd", "lapd", "fdny", "cpd", "chp", "county", "rescue", "atc", "tower", "approach"
]

BLOCKED_KEYWORDS = [
    "music", "hits", "rock", "pop", "jazz", "hip hop", "rap",
    "country", "sports", "podcast", "comedy", "oldies",
    "gospel", "christian", "top 40", "classic", "soul",
    "r&b", "blues", "metal", "indie", "dance", "edm", "latin", "spanish",
    "reggae", "lounge", "chill", "live365", "iheart", "npr", "bbc",
    "university", "college", "smooth", "acoustic", "beats", "dj", "house", "techno"
]

def is_pure_walkie_talkie(name, tags, url, bitrate=0):
    combined = f"{name} {tags}".lower()
    url_lower = url.lower()
    
    # বাণিজ্যিক FM/AM রেডিও ও কল-সাইন বাদ
    if re.search(r'\b\d{2,3}\.\d\s*(?:fm|am)?\b', name.lower()):
        return False
    if re.match(r'^[KW][A-Z]{3}\b', name):
        return False
        
    for bad in BLOCKED_KEYWORDS:
        if re.search(rf'\b{re.escape(bad)}\b', combined) or bad in url_lower:
            return False
            
    try:
        if bitrate and int(bitrate) >= 192:
            return False
    except ValueError:
        pass
        
    for good in STRICT_SCANNER_KEYWORDS:
        if re.search(rf'\b{re.escape(good)}\b', combined):
            return True
            
    return False

def normalize_state(raw_state, station_name):
    clean = raw_state.strip()
    for abbr, full_name in US_STATES.items():
        if clean.lower() == full_name.lower() or clean.upper() == abbr:
            return full_name
            
    for abbr, full_name in US_STATES.items():
        if re.search(rf'\b{re.escape(full_name)}\b', station_name, re.IGNORECASE):
            return full_name
        if re.search(rf'(?:,|\(|\s-\s|\s){abbr}(?:\)|\s|$)', station_name):
            return full_name
            
    # শহরের নাম থেকে স্টেট বের করা
    name_lower = station_name.lower()
    for city_key, mapped_state in CITY_TO_STATE.items():
        if re.search(rf'\b{re.escape(city_key)}\b', name_lower):
            return mapped_state
            
    return "USA / National"

def extract_subtitle(name, state):
    county_match = re.search(r'([A-Za-z\s]+County)', name, re.IGNORECASE)
    if county_match:
        county = county_match.group(1).strip().title()
        return f"{county}, {state}" if state != "USA / National" else county
    return state

headers = {"User-Agent": "USPoliceScannerApp/1.0"}
stations_by_url = {}

RB_HOSTS = ["de1.api.radio-browser.info", "at1.api.radio-browser.info", "nl1.api.radio-browser.info"]

# hidebroken সরানো হয়েছে এবং অনেক বেশি ট্যাগ ও নাম যোগ করা হয়েছে যাতে ৫০+ ফিড আসে
RB_QUERIES = [
    {"tag": "scanner", "limit": "500"},
    {"tag": "police", "limit": "500"},
    {"tag": "dispatch", "limit": "500"},
    {"tag": "public safety", "limit": "500"},
    {"tag": "emergency", "limit": "500"},
    {"tag": "atc", "limit": "300"},
    {"name": "police", "limit": "500"},
    {"name": "dispatch", "limit": "500"},
    {"name": "sheriff", "limit": "500"},
    {"name": "scanner", "limit": "500"},
    {"name": "fire", "limit": "500"},
    {"name": "ems", "limit": "500"},
    {"name": "patrol", "limit": "500"},
    {"name": "county", "limit": "500"}
]

for params in RB_QUERIES:
    query_string = urllib.parse.urlencode(params)
    for host in RB_HOSTS:
        full_url = f"https://{host}/json/stations/search?{query_string}"
        req = urllib.request.Request(full_url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
                for item in data:
                    stream_url = (item.get("url_resolved") or item.get("url") or "").strip()
                    name = item.get("name", "").strip()
                    tags = item.get("tags", "")
                    bitrate = item.get("bitrate", 0)
                    country = (item.get("countrycode") or "").upper()
                    raw_state = item.get("state", "")
                    
                    if not stream_url or not name or stream_url in stations_by_url:
                        continue
                    if not is_pure_walkie_talkie(name, tags, stream_url, bitrate):
                        continue
                        
                    final_state = normalize_state(raw_state, name)
                    
                    # অন্য দেশের (যেমন: UK, Australia, Germany) স্টেশন বাদ দিয়ে শুধু US/English স্ক্যানার রাখা
                    if country and country not in ["US", "CA", ""]:
                        continue
                        
                    votes = item.get("votes", 0)
                    station_id = item.get("stationuuid") or hashlib.md5(stream_url.encode()).hexdigest()
                    
                    stations_by_url[stream_url] = {
                        "id": station_id,
                        "name": name,
                        "state": final_state,
                        "city": extract_subtitle(name, final_state),
                        "tags": tags,
                        "listeners": votes,
                        "streamUrl": stream_url,
                        "isLive": True
                    }
                break
        except Exception:
            continue

# Xiph / Icecast Directory থেকে সব পাবলিক স্ক্যানার আনা
try:
    icecast_url = "https://dir." + "xiph.org/yp.xml"
    req = urllib.request.Request(icecast_url, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as response:
        xml_data = response.read()
        root = ET.fromstring(xml_data)
        for entry in root.findall("entry"):
            name = (entry.findtext("server_name") or "").strip()
            stream_url = (entry.findtext("listen_url") or "").strip()
            genre = (entry.findtext("genre") or "").strip()
            bitrate = entry.findtext("bitrate") or "0"
            
            if not stream_url or not name or stream_url in stations_by_url:
                continue
            if not is_pure_walkie_talkie(name, genre, stream_url, bitrate):
                continue
                
            final_state = normalize_state("", name)
            station_id = hashlib.md5(stream_url.encode()).hexdigest()
            stations_by_url[stream_url] = {
                "id": station_id,
                "name": name,
                "state": final_state,
                "city": extract_subtitle(name, final_state),
                "tags": genre,
                "listeners": 1,
                "streamUrl": stream_url,
                "isLive": True
            }
except Exception as e:
    print(f"Icecast skipped: {e}")

stations_list = sorted(stations_by_url.values(), key=lambda x: (-x["listeners"], x["state"], x["name"]))

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(stations_list, f, indent=2, ensure_ascii=False)

print(f"Total scanner stations saved: {len(stations_list)}")
