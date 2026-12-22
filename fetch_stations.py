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

# ১. শুধুমাত্র আসল স্ক্যানার ও ডিসপ্যাচ সম্পর্কিত শব্দ
STRICT_SCANNER_KEYWORDS = [
    "police", "dispatch", "sheriff", "scanner", "public safety",
    "state patrol", "highway patrol", "trooper", "fire department",
    "fire/ems", "fire & ems", "fire and ems", "nypd", "lapd", "cpd", "chp"
]

# ২. যেকোনো মিউজিক, এফএম/এএম রেডিও, পডকাস্ট বা নিউজ চ্যানেল বাদ দেওয়ার তালিকা
BLOCKED_KEYWORDS = [
    "music", "hits", "fm", "am", "rock", "pop", "jazz", "hip hop", "rap",
    "country", "news", "talk", "sports", "podcast", "comedy", "oldies",
    "gospel", "christian", "radio", "mix", "top 40", "classic", "soul",
    "r&b", "blues", "metal", "indie", "dance", "edm", "latin", "spanish",
    "reggea", "reggae", "lounge", "chill", "live365", "iheart", "npr", "bbc",
    "streamguys", "townsquare", "audacy", "cumulus", "university", "college"
]

def is_pure_walkie_talkie_scanner(item):
    name = item.get("name", "").strip()
    tags = item.get("tags", "").lower()
    url = (item.get("url_resolved") or item.get("url") or "").lower()
    bitrate = item.get("bitrate", 0)
    
    combined_text = f"{name} {tags}".lower()
    
    # ফিল্টার ১: FM/AM ফ্রিকোয়েন্সি থাকলে (যেমন: 99.5, 104.3, WXYZ) বাদ
    if re.search(r'\b\d{2,3}\.\d\b', name):
        return False
    if re.match(r'^[KW][A-Z]{3}\b', name): # US বাণিজ্যিক রেডিও কল-সাইন (যেমন: WNYC, KROQ)
        return False
        
    # ফিল্টার ২: মিউজিক বা বাণিজ্যিক স্ট্রিম সার্ভার থাকলে বাদ
    for bad in BLOCKED_KEYWORDS:
        if re.search(rf'\b{re.escape(bad)}\b', combined_text) or bad in url:
            return False
            
    # ফিল্টার ৩: হাই-বিটরেট মিউজিক স্ট্রিম (128kbps বা তার বেশি) বাদ দেওয়া
    # পুলিশ ওয়াকি-টকি অডিও সবসময় 16kbps থেকে 64kbps-এর মধ্যে হয়
    if bitrate >= 128:
        return False
        
    # ফিল্টার ৪: নামের ভেতরে অবশ্যই পুলিশ/ডিসপ্যাচ/স্ক্যানার শব্দ থাকতে হবে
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

# শুধুমাত্র স্ক্যানার এবং পুলিশ ডিসপ্যাচ কোয়েরি
QUERIES = [
    {"countrycode": "US", "tag": "scanner", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "dispatch", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "sheriff", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "scanner", "hidebroken": "true", "limit": "500"}
]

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
                    if not is_pure_walkie_talkie_scanner(item):
                        continue
                        
                    station_id = item.get("stationuuid")
                    stream_url = item.get("url_resolved") or item.get("url")
                    name = item.get("name", "").strip()
                    raw_state = item.get("state", "")
                    tags = item.get("tags", "")
                    votes = item.get("votes", 0)
                    
                    if station_id and stream_url and name:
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

print(f"Total pure police/dispatch walkie-talkie feeds saved: {len(stations_list)}")
