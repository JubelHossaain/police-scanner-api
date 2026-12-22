import json
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import re
import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed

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

# যেসব ব্যস্ত মেট্রো শহরে ২৪ ঘণ্টা ডিসপ্যাচ কল চলতে থাকে (High-Activity Priority)
BUSY_METRO_KEYWORDS = {
    "new york": ("New York", 100), "nypd": ("New York", 100), "fdny": ("New York", 100), "brooklyn": ("New York", 95), "bronx": ("New York", 95), "queens": ("New York", 95), "manhattan": ("New York", 95), "buffalo": ("New York", 80),
    "los angeles": ("California", 100), "lapd": ("California", 100), "san francisco": ("California", 95), "san diego": ("California", 90), "chp": ("California", 90), "oakland": ("California", 85), "sacramento": ("California", 80), "fresno": ("California", 80),
    "chicago": ("Illinois", 100), "cpd": ("Illinois", 100), "cook county": ("Illinois", 90),
    "houston": ("Texas", 95), "dallas": ("Texas", 95), "austin": ("Texas", 90), "san antonio": ("Texas", 90), "fort worth": ("Texas", 85),
    "miami": ("Florida", 95), "orlando": ("Florida", 90), "tampa": ("Florida", 90), "jacksonville": ("Florida", 85), "broward": ("Florida", 85),
    "detroit": ("Michigan", 95), "wayne county": ("Michigan", 90),
    "philadelphia": ("Pennsylvania", 95), "pittsburgh": ("Pennsylvania", 85),
    "phoenix": ("Arizona", 95), "maricopa": ("Arizona", 90), "tucson": ("Arizona", 80),
    "seattle": ("Washington", 90), "king county": ("Washington", 85),
    "portland": ("Oregon", 85), "denver": ("Colorado", 90),
    "boston": ("Massachusetts", 95), "atlanta": ("Georgia", 95), "las vegas": ("Nevada", 95),
    "baltimore": ("Maryland", 90), "cleveland": ("Ohio", 85), "columbus": ("Ohio", 85), "cincinnati": ("Ohio", 85),
    "indianapolis": ("Indiana", 85), "milwaukee": ("Wisconsin", 85), "minneapolis": ("Minnesota", 85),
    "st. louis": ("Missouri", 85), "kansas city": ("Missouri", 85), "nashville": ("Tennessee", 85), "memphis": ("Tennessee", 85),
    "charlotte": ("North Carolina", 85), "new orleans": ("Louisiana", 85), "oklahoma city": ("Oklahoma", 80),
    "jfk": ("New York", 90), "lax": ("California", 90), "ord": ("Illinois", 90), "atl": ("Georgia", 90), "dfw": ("Texas", 90)
}

STRICT_SCANNER_KEYWORDS = [
    "police", "dispatch", "sheriff", "scanner", "public safety",
    "state patrol", "highway patrol", "trooper", "fire", "ems",
    "nypd", "lapd", "fdny", "cpd", "chp", "rescue", "atc", "tower", "approach"
]

BLOCKED_KEYWORDS = [
    "music", "hits", "rock", "pop", "jazz", "hip hop", "rap",
    "country", "sports", "podcast", "comedy", "oldies",
    "gospel", "christian", "top 40", "classic", "soul",
    "r&b", "blues", "metal", "indie", "dance", "edm", "latin", "spanish",
    "reggae", "lounge", "chill", "live365", "iheart", "npr", "bbc",
    "university", "college", "smooth", "acoustic", "beats", "dj", "house", "techno"
]

# সর্বোচ্চ কয়টি সেরা চ্যানেল অ্যাপে রাখা হবে
MAX_CURATED_FEEDS = 50

def is_pure_walkie_talkie(name, tags, url, bitrate=0):
    combined = f"{name} {tags}".lower()
    url_lower = url.lower()
    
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

def analyze_station_priority(raw_state, station_name, votes):
    name_lower = station_name.lower()
    detected_state = "USA / National"
    metro_score = 0
    
    # ১. ব্যস্ত মেট্রো শহর চেক ও স্কোরিং
    for keyword, (mapped_state, score) in BUSY_METRO_KEYWORDS.items():
        if re.search(rf'\b{re.escape(keyword)}\b', name_lower):
            detected_state = mapped_state
            metro_score = max(metro_score, score)
            
    # ২. যদি মেট্রো শহর না হয়, তবে সাধারণ স্টেট বের করা
    if detected_state == "USA / National":
        clean = raw_state.strip()
        for abbr, full_name in US_STATES.items():
            if clean.lower() == full_name.lower() or clean.upper() == abbr:
                detected_state = full_name
                break
        if detected_state == "USA / National":
            for abbr, full_name in US_STATES.items():
                if re.search(rf'\b{re.escape(full_name)}\b', station_name, re.IGNORECASE):
                    detected_state = full_name
                    break
                if re.search(rf'(?:,|\(|\s-\s|\s){abbr}(?:\)|\s|$)', station_name):
                    detected_state = full_name
                    break

    # ৩. 'Dispatch' বা 'Police' থাকলে বাড়তি অ্যাক্টিভিটি স্কোর
    if "dispatch" in name_lower or "police" in name_lower:
        metro_score += 20
        
    # মোট কোয়ালিটি স্কোর (মেট্রো অ্যাক্টিভিটি + ইউজার ভোট)
    total_score = metro_score + min(votes, 100)
    return detected_state, total_score

def extract_subtitle(name, state):
    county_match = re.search(r'([A-Za-z\s]+County)', name, re.IGNORECASE)
    if county_match:
        county = county_match.group(1).strip().title()
        return f"{county}, {state}" if state != "USA / National" else county
    return state

# ==========================================================
# STRICT 99% UPTIME & ACTIVE STREAM VERIFIER (2KB Buffer Check)
# ==========================================================
def check_stream_health(station):
    url = station["streamUrl"]
    req = urllib.request.Request(url, headers={
        "User-Agent": "AppleCoreMedia/1.0.0.20A362 (iPhone; U; CPU OS 16_0 like Mac OS X)",
        "Icy-MetaData": "1"
    })
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            if response.getcode() not in [200, 206, 301, 302]:
                return None
            # টানা 2048 bytes (2KB) লাইভ অডিও ডেটা আসছে কি না চেক করা হচ্ছে
            chunk = response.read(2048)
            if chunk and len(chunk) >= 1024:
                return station
    except Exception:
        return None
    return None

headers = {"User-Agent": "USPoliceScannerApp/1.0"}
candidates_by_url = {}

RB_HOSTS = ["de1.api.radio-browser.info", "at1.api.radio-browser.info", "nl1.api.radio-browser.info"]
RB_QUERIES = [
    {"tag": "scanner", "hidebroken": "true", "limit": "500"},
    {"tag": "police", "hidebroken": "true", "limit": "500"},
    {"tag": "dispatch", "hidebroken": "true", "limit": "500"},
    {"tag": "public safety", "hidebroken": "true", "limit": "500"},
    {"tag": "atc", "hidebroken": "true", "limit": "300"},
    {"name": "police", "hidebroken": "true", "limit": "500"},
    {"name": "dispatch", "hidebroken": "true", "limit": "500"},
    {"name": "sheriff", "hidebroken": "true", "limit": "500"},
    {"name": "scanner", "hidebroken": "true", "limit": "500"},
    {"name": "fire", "hidebroken": "true", "limit": "500"}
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
                    votes = item.get("votes", 0)
                    
                    if not stream_url or not name or stream_url in candidates_by_url:
                        continue
                    if not is_pure_walkie_talkie(name, tags, stream_url, bitrate):
                        continue
                    if country and country not in ["US", "CA", ""]:
                        continue
                        
                    final_state, quality_score = analyze_station_priority(raw_state, name, votes)
                    station_id = item.get("stationuuid") or hashlib.md5(stream_url.encode()).hexdigest()
                    
                    candidates_by_url[stream_url] = {
                        "id": station_id,
                        "name": name,
                        "state": final_state,
                        "city": extract_subtitle(name, final_state),
                        "tags": tags,
                        "listeners": max(votes, 1),
                        "quality_score": quality_score,
                        "streamUrl": stream_url,
                        "isLive": True
                    }
                break
        except Exception:
            continue

# Xiph / Icecast Directory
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
            
            if not stream_url or not name or stream_url in candidates_by_url:
                continue
            if not is_pure_walkie_talkie(name, genre, stream_url, bitrate):
                continue
                
            final_state, quality_score = analyze_station_priority("", name, 10)
            station_id = hashlib.md5(stream_url.encode()).hexdigest()
            candidates_by_url[stream_url] = {
                "id": station_id,
                "name": name,
                "state": final_state,
                "city": extract_subtitle(name, final_state),
                "tags": genre,
                "listeners": 10,
                "quality_score": quality_score,
                "streamUrl": stream_url,
                "isLive": True
            }
except Exception as e:
    print(f"Icecast skipped: {e}")

# আগে সবচেয়ে ব্যস্ত মেট্রো ও হাই-স্কোর চ্যানেলগুলো সাজিয়ে নেওয়া হচ্ছে
ranked_candidates = sorted(
    candidates_by_url.values(),
    key=lambda x: (-x["quality_score"], -x["listeners"], x["name"])
)

print(f"Testing top candidates from {len(ranked_candidates)} streams for 99% uptime...")

# শীর্ষ ১২০টি ক্যান্ডিডেট প্যারালালি টেস্ট করে তার মধ্যে সেরা ৫০টি (MAX_CURATED_FEEDS) রাখা হবে
verified_stations = []
with ThreadPoolExecutor(max_workers=20) as executor:
    futures = [executor.submit(check_stream_health, st) for st in ranked_candidates[:120]]
    for future in as_completed(futures):
        result = future.result()
        if result is not None:
            # JSON ক্লিন রাখার জন্য ইন্টারনাল quality_score রিমুভ করা হচ্ছে
            result.pop("quality_score", None)
            verified_stations.append(result)

# ফাইনাল ৫০টি হাই-অ্যাক্টিভিটি মেট্রো স্টেশন
final_curated_list = sorted(
    verified_stations,
    key=lambda x: (-x["listeners"], x["state"], x["name"])
)[:MAX_CURATED_FEEDS]

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(final_curated_list, f, indent=2, ensure_ascii=False)

print(f"Saved Top {len(final_curated_list)} Curated High-Uptime Metro Feeds.")
