"""Builds geo.duckdb for Wardha: synthetic demo layers, plus OSM water if Overpass answers."""
import json, math, random
from pathlib import Path
import duckdb, requests

DB = Path(__file__).with_name("geo.duckdb")
LON, LAT = 78.6022, 20.7453
AREA = "ST_Area(ST_Transform({g},'EPSG:4326','EPSG:32644',true))/1e6"  # UTM 44N, m²→km²

def blob(dx, dy, rx, ry, n=14):
    """Irregular polygon, offsets and radii in degrees from Wardha centre."""
    pts = []
    for i in range(n):
        a, k = 2 * math.pi * i / n, random.uniform(.8, 1.15)
        pts.append([LON + dx + rx * k * math.cos(a), LAT + dy + ry * k * math.sin(a)])
    return {"type": "Polygon", "coordinates": [pts + [pts[0]]]}

def line(*offsets):
    return {"type": "LineString", "coordinates": [[LON + x, LAT + y] for x, y in offsets]}

SERVERS = ["https://overpass-api.de/api/interpreter",
           "https://overpass.kumi.systems/api/interpreter",
           "https://overpass.private.coffee/api/interpreter"]
CACHE = Path(__file__).with_name("osm_cache.json")

def download_osm():
    """Returns OSM elements from the cache or the first Overpass server that answers."""
    if CACHE.exists():
        print("Using cached OSM data (delete osm_cache.json to download again)")
        return json.loads(CACHE.read_text(encoding="utf-8"))
    far, near = f"(around:30000,{LAT},{LON})", f"(around:15000,{LAT},{LON})"
    q = (f'[out:json][timeout:60];(way{far}[waterway~"^(river|canal)$"];way{far}[natural=water];'
         f'way{near}[highway~"^(trunk|primary|secondary)$"];nwr{near}[power=substation];);out geom;')
    for url in SERVERS:
        try:
            r = requests.post(url, data={"data": q}, headers={"User-Agent": "geo-copilot-demo/1.0"}, timeout=90)
            r.raise_for_status()
            found = r.json()["elements"]
            if found:
                CACHE.write_text(json.dumps(found), encoding="utf-8")
                return found
            print(f"{url} returned no data")
        except Exception as ex:
            print(f"{url} failed: {ex}")
    return []

def parse_osm(elements):
    water, infra = [], []
    for e in elements:
        tags = e.get("tags", {})
        pts = [[p["lon"], p["lat"]] for p in e.get("geometry", []) if p]
        label = lambda kind: f"{tags.get('name:en') or tags.get('name') or 'Unnamed ' + kind} (OSM {e['id']})"
        if tags.get("power") == "substation":
            if not pts and "lat" in e:
                pts = [[e["lon"], e["lat"]]]
            if pts:
                centre = [sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)]
                infra.append((label("substation"), "substation", {"type": "Point", "coordinates": centre}))
            continue
        if len(pts) < 2:
            continue
        line_geom = {"type": "LineString", "coordinates": pts}
        way = tags.get("waterway")
        if way in ("river", "canal"):
            water.append((label(way), way, line_geom))
            if way == "canal":
                infra.append((label(way), way, line_geom))
        elif tags.get("natural") == "water" and len(pts) > 3 and pts[0] == pts[-1]:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(max(xs) - min(xs), max(ys) - min(ys)) < .002:
                continue  # skip tiny ponds
            kind = tags.get("water") if tags.get("water") in ("river", "canal", "reservoir") else "lake"
            water.append((label(kind), kind, {"type": "Polygon", "coordinates": [pts]}))
        elif "highway" in tags:
            infra.append((label("road"), "road", line_geom))
    return water, infra

def main():
    random.seed(42)
    con = duckdb.connect(str(DB))
    con.execute("INSTALL spatial; LOAD spatial;")
    schema = {
        "admin_boundaries": "id INTEGER, name VARCHAR, zone_type VARCHAR, area_sqkm DOUBLE, geom GEOMETRY",
        "water_bodies": "id INTEGER, name VARCHAR, water_type VARCHAR, geom GEOMETRY",
        "land_use_zones": "id INTEGER, name VARCHAR, category VARCHAR, crop_type VARCHAR, ndvi_baseline DOUBLE, geom GEOMETRY",
        "infrastructure": "id INTEGER, name VARCHAR, infra_type VARCHAR, geom GEOMETRY",
    }
    for t, cols in schema.items():
        con.execute(f"DROP TABLE IF EXISTS {t}; CREATE TABLE {t} ({cols})")

    def add(table, *values, geom):
        marks = ",".join("?" * len(values))
        con.execute(f"INSERT INTO {table} VALUES ({marks}, ST_GeomFromGeoJSON(?))", [*values, json.dumps(geom)])

    for i, (name, kind, g) in enumerate([
        ("Wardha study area (demo)", "district_core", blob(0, 0, .18, .15, 24)),
        ("Wardha city (demo)", "city", blob(0, 0, .035, .03)),
        ("Sevagram (demo)", "village", blob(.065, -.01, .018, .015))], 1):
        area = con.execute("SELECT " + AREA.format(g="ST_GeomFromGeoJSON(?)"), [json.dumps(g)]).fetchone()[0]
        add("admin_boundaries", i, name, kind, round(area, 2), geom=g)

    osm_water, osm_infra = parse_osm(download_osm())
    water = [
        ("Dham River (demo)", "river", line((-.14, .10), (-.07, .06), (-.02, .045), (.05, .02), (.12, -.04))),
        ("Wardha River reach (demo)", "river", line((-.17, -.04), (-.11, -.08), (-.03, -.10), (.08, -.13))),
        ("Northwest reservoir (demo)", "reservoir", blob(-.10, .085, .022, .016)),
        ("East lake (demo)", "lake", blob(.09, .05, .012, .009)),
    ]
    water = osm_water or water  # real data replaces the sample shapes, never mixes with them
    for i, (name, kind, g) in enumerate(water, 1):
        add("water_bodies", i, name, kind, geom=g)

    crops = ["cotton", "soybean", "tur", "wheat", "chickpea", "orange"]
    n = 0
    for gx in range(-4, 5):
        for gy in range(-3, 4):
            if abs(gx) <= 1 and gy == 0:
                continue
            n += 1
            if (gx + 2 * gy) % 11 == 0:
                cat, crop, ndvi = "forest", None, random.uniform(.55, .75)
            else:
                cat, crop, ndvi = "agricultural", random.choice(crops), random.uniform(.2, .65)
            add("land_use_zones", n, f"{(crop or cat).title()} block {n} (demo)", cat, crop,
                round(ndvi, 2), geom=blob(gx * .033, gy * .035, .013, .013, 8))
    add("land_use_zones", n + 1, "Wardha urban core (demo)", "urban", None, .18, geom=blob(0, 0, .03, .022))

    sample = [
        ("East-west highway (demo)", "road", line((-.17, -.005), (0, 0), (.17, .015))),
        ("North-south road (demo)", "road", line((.01, -.15), (0, 0), (-.015, .15))),
        ("Reservoir canal (demo)", "canal", line((-.10, .085), (-.06, .02), (-.05, -.06))),
        ("Substation A (demo)", "substation", {"type": "Point", "coordinates": [LON + .04, LAT + .025]}),
        ("Substation B (demo)", "substation", {"type": "Point", "coordinates": [LON - .07, LAT - .075]})]
    # Fall back to sample shapes per type, so a type missing from OSM still works.
    have = {kind for _, kind, _ in osm_infra}
    rows = osm_infra + [item for item in sample if item[1] not in have]
    for i, (name, kind, g) in enumerate(rows, 1):
        add("infrastructure", i, name, kind, geom=g)
    print(f"From OSM: {len(osm_water)} water features, {len(osm_infra)} infrastructure features")
    print(f"Sample infrastructure still used: {len(rows) - len(osm_infra)}")

    for t in schema:
        con.execute(f"CREATE INDEX {t}_rtree ON {t} USING RTREE (geom)")
        count = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        assert count > 0, f"{t} is empty"
        cols = ", ".join(f"{r[0]} {r[1]}" for r in con.execute(f"DESCRIBE {t}").fetchall())
        print(f"{t}: {count} rows | {cols}")
    con.close()

if __name__ == "__main__":
    main()