import json
import urllib.request
import urllib.parse

HOST = "de1.api.radio-browser.info"
PATH = "/json/stations/search"

QUERIES = [
    {"countrycode": "US", "tag": "scanner", "hidebroken": "true", "limit": "200"},
    {"countrycode": "US", "name": "police", "hidebroken": "true", "limit": "200"},
    {"countrycode": "US", "tag": "police", "hidebroken": "true", "limit": "200"}
]

headers = {"User-Agent": "USPoliceScannerApp/1.0"}
stations_dict = {}

for params in QUERIES:
    query_string = urllib.parse.urlencode(params)
    full_url = f"https://{HOST}{PATH}?{query_string}"
    print("Fetching:", full_url)
    
    req = urllib.request.Request(full_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
            print(f"Found {len(data)} items for {params}")
            for item in data:
                station_id = item.get("stationuuid")
                stream_url = item.get("url_resolved") or item.get("url")
                name = item.get("name", "").strip()
                state = item.get("state", "").strip() or "United States"
                
                if station_id and stream_url and name:
                    stations_dict[station_id] = {
                        "id": station_id,
                        "name": name,
                        "state": state,
                        "city": state,
                        "streamUrl": stream_url,
                        "isLive": True
                    }
    except Exception as e:
        print(f"Error: {e}")

stations_list = sorted(stations_dict.values(), key=lambda x: x["name"])

with open("stations.json", "w", encoding="utf-8") as f:
    json.dump(stations_list, f, indent=2, ensure_ascii=False)

print(f"Total saved: {len(stations_list)} stations.")
