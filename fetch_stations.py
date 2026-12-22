import json
import urllib.request
import urllib.parse
import re

HOSTS = [
    "de1.api.radio-browser.info",
    "at1.api.radio-browser.info",
    "nl1.api.radio-browser.info"
]
PATH = "/json/stations/search"

# ইউএসএ-র ৫০টি স্টেট + Washington D.C.-এর পূর্ণাঙ্গ তালিকা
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

# যেসব শব্দ থাকলে আসল পুলিশ/ফায়ার স্ক্যানার হিসেবে গণ্য হবে
INCLUDE_KEYWORDS = [
    "police", "dispatch", "sheriff", "fire", "ems", "scanner",
    "public safety", "trooper", "patrol", "pd", "fd", "emergency", "rescue", "atc"
]

# মিউজিক বা সাধারণ রেডিও বাদ দেওয়ার ফিল্টার
EXCLUDE_KEYWORDS = [
    "music", "hits", "rock", "pop", "jazz", "hip hop", "rap",
    "country music", "sports", "podcast", "comedy", "oldies", "gospel", "christian"
]

def normalize_state(raw_state, station_name):
    # ১. API-তে দেওয়া state চেক করা
    clean = raw_state.strip()
    for abbr, full_name in US_STATES.items():
        if clean.lower() == full_name.lower() or clean.upper() == abbr:
            return full_name
            
    # ২. যদি API-তে state না থাকে, তবে স্টেশনের নামের ভেতর থেকে স্টেট খোঁজা
    for abbr, full_name in US_STATES.items():
        if re.search(rf'\b{re.escape(full_name)}\b', station_name, re.IGNORECASE):
            return full_name
        # নামের শেষে বা কমা দিয়ে ", TX" বা "(CA)" থাকলে ধরা
        if re.search(rf'(?:,|\(|\s-\s|\s){abbr}(?:\)|\s|$)', station_name):
            return full_name
            
    return "Other / National"

def is_valid_scanner(name, tags):
    combined = f"{name} {tags}".lower()
    for bad in EXCLUDE_KEYWORDS:
        if re.search(rf'\b{re.escape(bad)}\b', combined):
            return False
    for good in INCLUDE_KEYWORDS:
        if re.search(rf'\b{re.escape(good)}\b', combined):
            return True
    return False

def extract_subtitle(name, state):
    county_match = re.search(r'([A-Za-z\s]+County)', name, re.IGNORECASE)
    if county_match:
        county = county_match.group(1).strip().title()
        return f"{county}, {state}" if state != "Other / National" else county
    return state

# জেনারেল সার্চ + প্রতিটি স্টেটের নাম ধরে আলাদা সার্চ যাতে কোনো স্টেট বাদ না পড়ে
QUERIES = [
    {"countrycode": "US", "tag": "scanner", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "sheriff", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "dispatch", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "fire", "hidebroken": "true", "limit": "500"}
]

# সব ৫০টি স্টেটের জন্য আলাদা স্ক্যানার সার্চ যোগ করা
for state_name in US_STATES.values():
    QUERIES.append({"countrycode": "US", "state": state_name, "tag": "scanner", "hidebroken": "true", "limit": "100"})
    QUERIES.append({"countrycode": "US", "state": state_name, "name": "police", "hidebroken": "true", "limit": "100"})

headers = {"User-Agent": "USPoliceScannerApp/1.0"}
stations_dict = {}

for params in QUERIES:
    query_string = urllib.parse.urlencode(params)
    for host in HOSTS:
        full_url = f"https://{host}{PATH}?{query_string}"
        req = urllib.request.Request(full_url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
                for item in data:
                    station_id = item.get("stationuuid")
                    stream_url = item.get("url_resolved") or item.get("url")
                    name = item.get("name", "").strip()
                    raw_state = item.get("state", "")
                    tags = item.get("tags", "")
                    votes = item.get("votes", 0)
                    
                    if station_id and stream_url and name and is_valid_scanner(name, tags):
                        final_state = normalize_state(raw_state, name)
                        subtitle = extract_subtitle(name, final_state)
                        stations_dict[station_id] = {
                            "id": station_id,
                            "name": name,
                            "state": final_state,
                            "city": subtitle,
                            "tags": tags,
                            "listeners": votes,
                            "streamUrl": stream_url,
                            "isLive": True
                        }
                break
        except Exception as e:
            continue

stations_list = sorted(stations_dict.values(), key=lambda x: (-x["listeners"], x["state"], x["name"]))

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(stations_list, f, indent=2, ensure_ascii=False)

print(f"Total US stations saved across all states: {len(stations_list)}")
