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

# পাবলিক সেফটি এবং স্ক্যানার সংক্রান্ত সব সার্চ কোয়েরি
QUERIES = [
    {"countrycode": "US", "tag": "scanner", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "police dispatch", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "sheriff", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "fire and ems", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "public safety", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "county", "tag": "scanner", "hidebroken": "true", "limit": "500"}
]

# যেসব শব্দ থাকলে আসল পুলিশ/ফায়ার স্ক্যানার হিসেবে গণ্য হবে
INCLUDE_KEYWORDS = [
    "police", "dispatch", "sheriff", "fire", "ems", "scanner", 
    "public safety", "trooper", "patrol", "pd", "fd", "emergency services", "rescue"
]

# যেসব শব্দ থাকলে (যেমন: মিউজিক, পডকাস্ট, নিউজ) বাদ দেওয়া হবে
EXCLUDE_KEYWORDS = [
    "music", "hits", "fm", "rock", "pop", "jazz", "hip hop", "rap", 
    "country music", "news", "talk", "sports", "podcast", "comedy", "oldies"
]

US_MAJOR_CITIES = [
    "New York", "NYPD", "Los Angeles", "LAPD", "Chicago", "Houston", "Phoenix",
    "Philadelphia", "San Antonio", "San Diego", "Dallas", "San Jose", "Austin",
    "Jacksonville", "Fort Worth", "Columbus", "Charlotte", "San Francisco",
    "Indianapolis", "Seattle", "Denver", "Washington", "Boston", "El Paso",
    "Nashville", "Detroit", "Oklahoma City", "Portland", "Las Vegas", "Memphis",
    "Louisville", "Baltimore", "Milwaukee", "Albuquerque", "Tucson", "Fresno",
    "Sacramento", "Kansas City", "Atlanta", "Miami", "Oakland", "Minneapolis",
    "Cleveland", "Tampa", "St. Louis", "Pittsburgh", "Cincinnati", "Orlando",
    "Des Moines", "Buffalo", "Springfield", "South Bend"
]

def is_valid_scanner(name, tags):
    combined = f"{name} {tags}".lower()
    # মিউজিক বা নিউজ চ্যানেল বাদ দেওয়া
    for bad in EXCLUDE_KEYWORDS:
        if re.search(rf'\b{re.escape(bad)}\b', combined):
            return False
    # আসল পুলিশ/ডিসপ্যাচ শব্দ আছে কি না চেক করা
    for good in INCLUDE_KEYWORDS:
        if re.search(rf'\b{re.escape(good)}\b', combined):
            return True
    return False

def extract_location_subtitle(name, state):
    # County নাম থাকলে বের করা (যেমন: "Polk County, Iowa")
    county_match = re.search(r'([A-Za-z\s]+County)', name, re.IGNORECASE)
    if county_match:
        county = county_match.group(1).strip().title()
        return f"{county}, {state}" if state != "United States" else county
    
    # শহরের নাম থাকলে বের করা
    for city in US_MAJOR_CITIES:
        if city.lower() in name.lower():
            clean_city = "New York" if city == "NYPD" else ("Los Angeles" if city == "LAPD" else city)
            return f"{clean_city}, {state}" if state != "United States" else clean_city
            
    return state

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
                    state = item.get("state", "").strip() or "United States"
                    tags = item.get("tags", "")
                    votes = item.get("votes", 0)
                    
                    if station_id and stream_url and name and is_valid_scanner(name, tags):
                        subtitle = extract_location_subtitle(name, state)
                        stations_dict[station_id] = {
                            "id": station_id,
                            "name": name,
                            "state": state,
                            "city": subtitle, # যেমন: "Wayne County, Michigan" বা "Chicago, Illinois"
                            "tags": tags,
                            "listeners": votes, # জনপ্রিয়তা অনুযায়ী সাজানোর জন্য
                            "streamUrl": stream_url,
                            "isLive": True
                        }
                break
        except Exception as e:
            print(f"Host {host} failed: {e}")

# জনপ্রিয়তা (listeners/votes) অনুযায়ী উপরে রাখা হচ্ছে (আপনার স্ক্রিনশটের 'Popular' ট্যাবের মতো)
stations_list = sorted(stations_dict.values(), key=lambda x: (-x["listeners"], x["name"]))

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(stations_list, f, indent=2, ensure_ascii=False)

print(f"Total clean police/scanner stations saved: {len(stations_list)}")
