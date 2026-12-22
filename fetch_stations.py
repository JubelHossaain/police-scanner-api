import json
import urllib.request

# US-এর 'scanner' এবং 'police' ট্যাগের সচল স্টেশন খোঁজার API
API_URLS = [
    "https://radio-browser.info",
    "https://radio-browser.info"
]

headers = {'User-Agent': 'USPoliceScannerApp/1.0'}
stations_dict = {}

for url in API_URLS:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            data = json.loads(response.read().decode())
            for item in data:
                station_id = item.get("stationuuid")
                stream_url = item.get("url_resolved")
                name = item.get("name", "").strip()
                state = item.get("state", "").strip() or "United States"
                
                # শুধু ভ্যালিড ও সচল স্ট্রিম যোগ করা হচ্ছে
                if station_id and stream_url and item.get("lastcheckok") == 1:
                    stations_dict[station_id] = {
                        "id": station_id,
                        "name": name,
                        "state": state,
                        "city": state,
                        "streamUrl": stream_url,
                        "isLive": True
                    }
    except Exception as e:
        print(f"Error fetching {url}: {e}")

# নামের বর্ণানুক্রমে সাজানো
stations_list = sorted(stations_dict.values(), key=lambda x: x["name"])

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(stations_list, f, indent=2, ensure_ascii=False)

print(f"Saved {len(stations_list)} live stations.")
