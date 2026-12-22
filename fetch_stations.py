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

# আসল পুলিশ/ফায়ার/ইএমএস ওয়াকি-টকি স্ক্যানার শনাক্ত করার শব্দ
STRICT_SCANNER_KEYWORDS = [
    "police", "dispatch", "sheriff", "scanner", "public safety",
    "state patrol", "highway patrol", "trooper", "fire department",
    "fire/ems", "fire & ems", "fire and ems", "nypd", "lapd", "cpd", "chp",
    "county fire", "county sheriff", "city police", "ems", "rescue", "atc"
]

# শুধুমাত্র মিউজিক, স্পোর্টস ও বাণিজ্যিক এফএম চ্যানেল বাদ দেওয়ার তালিকা ("radio" সরানো হয়েছে)
BLOCKED_KEYWORDS = [
    "music", "hits", "rock", "pop", "jazz", "hip hop", "rap",
    "country", "sports", "podcast", "comedy", "oldies",
    "gospel", "christian", "mix", "top 40", "classic", "soul",
    "r&b", "blues", "metal", "indie", "dance", "edm", "latin", "spanish",
    "reggae", "lounge", "chill", "live365", "iheart", "npr", "bbc",
    "university", "college", "smooth", "acoustic", "beats", "dj"
]

def is_pure_walkie_talkie(name, tags, url, bitrate=0):
    combined = f"{name} {tags}".lower()
    url_lower = url.lower()
    
    # বাণিজ্যিক FM/AM ফ্রিকোয়েন্সি (যেমন: 98.5 FM, 101.1) বাদ
    if re.search(r'\b\d{2,3}\.\d\s*(?:fm|am)?\b', name.lower()):
        return False
    # US বাণিজ্যিক রেডিও কল-সাইন (যেমন: WNYC, KROQ) বাদ
    if re.match(r'^[KW][A-Z]{3}\b', name):
        return False
        
    # গানের বা বাণিজ্যিক চ্যানেলের শব্দ থাকলে বাদ
    for bad in BLOCKED_KEYWORDS:
        if re.search(rf'\b{re.escape(bad)}\b', combined) or bad in url_lower:
            return False
            
    # খুব হাই-বিটরেট মিউজিক স্ট্রিম (192kbps+) বাদ
    try:
        if bitrate and int(bitrate) >= 192:
            return False
    except ValueError:
        pass
        
    # নাম বা ট্যাগে পুলিশ/ডিসপ্যাচ/স্ক্যানার শব্দ থাকতে হবে
    for good in STRICT_SCANNER_KEYWORDS:
        if re.search(rf'\b{re.escape(good)}\b', name.lower()):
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
    return "Other / National"

def extract_subtitle(name, state):
    county_match = re.search(r'([A-Za-z\s]+County)', name, re.IGNORECASE)
    if county_match:
        county = county_match.group(1).strip().title()
        return f"{county}, {state}" if state != "Other / National" else county
    return state

headers = {"User-Agent": "USPoliceScannerApp/1.0"}
stations_by_url = {}

# ==========================================
# SOURCE 1: Radio Browser API
# ==========================================
RB_HOSTS = ["de1.api.radio-browser.info", "at1.api.radio-browser.info", "nl1.api.radio-browser.info"]
RB_QUERIES = [
    {"countrycode": "US", "tag": "scanner", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "dispatch", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "public safety", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "dispatch", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "sheriff", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "scanner", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "fire", "hidebroken": "true", "limit": "500"}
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
                    
                    if not stream_url or not name or stream_url in stations_by_url:
                        continue
                    if not is_pure_walkie_talkie(name, tags, stream_url, bitrate):
                        continue
                        
                    raw_state = item.get("state", "")
                    votes = item.get("votes", 0)
                    station_id = item.get("stationuuid") or hashlib.md5(stream_url.encode()).hexdigest()
                    final_state = normalize_state(raw_state, name)
                    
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

# ==========================================
# SOURCE 2: Xiph / Icecast Public Directory
# ==========================================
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
            if final_state != "Other / National":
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
    print(f"Icecast directory fetch skipped: {e}")

stations_list = sorted(stations_by_url.values(), key=lambda x: (-x["listeners"], x["state"], x["name"]))

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(stations_list, f, indent=2, ensure_ascii=False)

print(f"Total unique pure walkie-talkie feeds saved: {len(stations_list)}")
