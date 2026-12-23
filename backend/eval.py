"""Run with the API up: python eval.py. Measures SQL execution validity, not answer correctness."""
import requests

API = "http://127.0.0.1:8000/chat"
BOX = {"type": "Polygon", "coordinates": [[[78.52, 20.70], [78.68, 20.70], [78.68, 20.80], [78.52, 20.80], [78.52, 20.70]]]}
CASES = [
    ("Find agricultural zones within 5 km of major water bodies", None),
    ("Calculate total area of low-NDVI (<0.35) cropland", None),
    ("Show infrastructure intersecting flood-prone zones near rivers", None),
    ("Analyze vegetation and water resources inside my drawn area", BOX),
    ("Which substations are within 3 km of a river?", None),
    ("Which forest blocks intersect the study area?", None),
    ("Total area of cotton fields", None),
    ("Cropland within 1 km of canals", None),
]

rows, ok = [], []
for i, (query, poly) in enumerate(CASES, 1):
    try:
        r = requests.post(API, json={"query": query, "drawn_geojson": poly}, timeout=120)
        r.raise_for_status()
        d = r.json()
        ok.append(d)
        rows.append(f"| {i} | {query} | yes | {d['retries']} | {d['metrics']['feature_count']} | {d['latency_ms']} |")
    except Exception as ex:
        rows.append(f"| {i} | {query} | no ({type(ex).__name__}) | - | - | - |")

print("| # | Query | Valid SQL | Retries | Features | Latency ms |\n|---|---|---|---|---|---|")
print("\n".join(rows))
n = len(ok)
print(f"\n| Metric | Value |\n|---|---|\n| SQL execution validity | {n}/{len(CASES)} |")
print(f"| Retry rate (of successful) | {sum(d['retries'] > 0 for d in ok) / n if n else 0:.0%} |")
print(f"| Average latency (successful) | {sum(d['latency_ms'] for d in ok) / n if n else 0:.0f} ms |")
