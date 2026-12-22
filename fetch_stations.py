import json
import urllib.request
import urllib.parse

# একাধিক সার্ভার ব্যাকআপ হিসেবে রাখা হলো যাতে ব্লক বা ডাউন না হয়
HOSTS = [
    "de1.api.radio-browser.info",
    "at1.api.radio-browser.info",
    "nl1.api.radio-browser.info"
]
PATH = "/json/stations/search"

# আরও বেশি স্টেশন পাওয়ার জন্য সব সম্পর্কিত ট্যাগ ও নাম যোগ করা হলো
QUERIES = [
    {"countrycode": "US", "tag": "scanner", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "tag": "fire", "hidebroken": "true", "limit": "300"},
    {"countrycode": "US", "tag": "ems", "hidebroken": "true", "limit": "300"},
    {"countrycode": "US", "name": "police", "hidebroken": "true", "limit": "500"},
    {"countrycode": "US", "name": "sheriff", "hidebroken": "true", "limit": "300"},
    {"countrycode": "US", "name": "dispatch", "hidebroken": "true", "limit": "300"},
    {"countrycode": "US", "name": "scanner", "hidebroken": "true", "limit": "500"}
]

# স্টেশনের নাম থেকে শহর (City) শনাক্ত করার জন্য প্রধান ইউএস শহরের লিস্ট
US_MAJOR_CITIES = [
    "New York", "NYPD", "Los Angeles", "LAPD", "Chicago", "Houston", "Phoenix",
    "Philadelphia", "San Antonio", "San Diego", "Dallas", "San Jose", "Austin",
    "Jacksonville", "Fort Worth", "Columbus", "Charlotte", "San Francisco",
    "Indianapolis", "Seattle", "Denver", "Washington", "Boston", "El Paso",
    "Nashville", "Detroit", "Oklahoma City", "Portland", "Las Vegas", "Memphis",
    "Louisville", "Baltimore", "Milwaukee", "Albuquerque", "Tucson", "Fresno",
    "Sacramento", "Kansas City", "Atlanta", "Miami", "Oakland", "Minneapolis",
    "Cleveland", "Tampa", "St. Louis", "Pittsburgh", "Cincinnati", "Orlando"
]

def extract_city(name, state):
    name_lower = name.lower()
    for city in US_MAJOR_CITIES:
        if city.lower() in name_lower:
            if city == "NYPD": return "New York"
            if city == "LAPD": return "Los Angeles"
            return city
    # যদি কোনো শহরের নাম না মেলে, তবে State বা "General" রিটার্ন করবে
    return state if state != "United States" else "General"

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
                    
                    if station_id and stream_url and name:
                        detected_city = extract_city(name, state)
                        stations_dict[station_id] = {
                            "id": station_id,
                            "name": name,
                            "state": state,
                            "city": detected_city,
                            "tags": tags,
                            "streamUrl": stream_url,
                            "isLive": True
                        }
                break # একটি হোস্ট সফল হলে পরের হোস্টে যাওয়ার দরকার নেই
        except Exception as e:
            print(f"Host {host} failed: {e}")

stations_list = sorted(stations_dict.values(), key=lambda x: (x["state"], x["city"], x["name"]))

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(stations_list, f, indent=2, ensure_ascii=False)

print(f"Total saved: {len(stations_list)} stations.")
