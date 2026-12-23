import json, math, os, time
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import duckdb
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from pystac_client import Client

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
MAX_ROWS = 500
state = {}

SYSTEM = """You write DuckDB spatial SQL for Wardha, India. Return JSON: {"sql": str, "explanation": str}.
Tables (geom is GEOMETRY, EPSG:4326, lon/lat order):
admin_boundaries(id, name, zone_type, area_sqkm, geom); zone_type: district_core|city|village
water_bodies(id, name, water_type, geom); water_type: river|canal|reservoir|lake
land_use_zones(id, name, category, crop_type, ndvi_baseline, geom); category: agricultural|forest|urban
infrastructure(id, name, infra_type, geom); infra_type: road|canal|substation
Rules:
- One read-only SELECT (WITH allowed). Never read files.
- Output one row per map feature with columns: id, name, layer (source table name), any useful attributes
  (keep ndvi_baseline for land use), and ST_AsGeoJSON(geom) AS geojson. No raw GEOMETRY columns.
  For totals or aggregates, still return the contributing features; the server totals area.
- For metres, project BOTH sides: ST_Transform(geom,'EPSG:4326','EPSG:32644',true), then
  ST_DWithin / ST_Distance / ST_Buffer. Never use degrees for distances.
- Use EXISTS for proximity joins so features are not duplicated. Use ST_Intersects for overlap.
- "Flood-prone" has no dataset: define it as within 500 m of a river and say so in explanation.
- "Major water bodies" means river, reservoir or lake.
- explanation: one or two sentences on the method and assumptions. Do not invent counts or values."""

@asynccontextmanager
async def lifespan(app):
    db = HERE / "geo.duckdb"
    if not db.exists():
        raise RuntimeError("Run python seed_data.py first")
    con = duckdb.connect(str(db), read_only=True)
    con.execute("LOAD spatial")
    con.execute("SET enable_external_access=false")  # generated SQL cannot read .env or the network
    con.execute("SET lock_configuration=true")
    state["con"] = con
    yield
    con.close()

app = FastAPI(title="GeoCopilot AI", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

class ChatRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    drawn_geojson: dict | None = None

def drawn_sql(g):
    """Rebuild the polygon from validated numbers only, so no user text reaches SQL."""
    try:
        g = g.get("geometry", g)
        ring = [[float(x), float(y)] for x, y in g["coordinates"][0]]
        assert g["type"] == "Polygon" and 4 <= len(ring) <= 200
        assert all(math.isfinite(v) for p in ring for v in p)
    except Exception:
        raise HTTPException(422, "drawn_geojson must be a GeoJSON Polygon")
    return f"ST_GeomFromGeoJSON('{json.dumps({'type': 'Polygon', 'coordinates': [ring]})}')"

def ask_llm(prompt):
    key = os.getenv("GEMINI_API_KEY")
    if not key or key == "your_key_here":
        raise HTTPException(503, "Set GEMINI_API_KEY in backend/.env and restart")
    client = genai.Client(api_key=key)
    config = types.GenerateContentConfig(system_instruction=SYSTEM, response_mime_type="application/json")
    last = None
    # Try the configured model first, then lighter ones; wait briefly between rounds.
    for wait in (0, 3):
        time.sleep(wait)
        for model in dict.fromkeys([MODEL, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]):
            try:
                return client.models.generate_content(model=model, contents=prompt, config=config).text or ""
            except Exception as ex:
                last = ex
                code = getattr(ex, "code", None)
                if code not in (404, 429, 500, 503):
                    raise HTTPException(502, f"Gemini request failed: {ex}")
                print(f"{model} unavailable ({code}), trying the next option")
    raise HTTPException(502, f"All Gemini models failed. Wait a minute and retry. Last error: {last}")

def run_sql(sql, limit=MAX_ROWS):
    cur = state["con"].cursor()
    statements = cur.extract_statements(sql)
    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
        raise ValueError("Only a single SELECT statement is allowed")
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    if "geojson" not in cols:
        raise ValueError("Result must include a column named geojson")
    feats = []
    for row in cur.fetchmany(limit):
        props = dict(zip(cols, row))
        geom = props.pop("geojson")
        if geom:
            props = json.loads(json.dumps(props, default=str))
            feats.append({"type": "Feature", "geometry": json.loads(geom), "properties": props})
    return feats

def area_sqkm(feats):
    geoms = [json.dumps(f["geometry"]) for f in feats if "Polygon" in f["geometry"]["type"]]
    if not geoms:
        return 0.0
    sql = """SELECT ST_Area(ST_Transform(ST_Union_Agg(ST_GeomFromGeoJSON(g)),
             'EPSG:4326','EPSG:32644',true))/1e6 FROM (SELECT unnest(?) AS g)"""
    return round(state["con"].cursor().execute(sql, [geoms]).fetchone()[0], 3)

def bbox_of(feats):
    def walk(c):
        if isinstance(c[0], (int, float)):
            yield c
        else:
            for x in c:
                yield from walk(x)
    pts = [p for f in feats for p in walk(f["geometry"]["coordinates"])]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3))

@lru_cache(maxsize=64)
def search_scene(bbox, day):
    cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", timeout=8)
    search = cat.search(collections=["sentinel-2-l2a"], bbox=bbox, max_items=1,
                        datetime=f"{time.strftime('%Y-%m-%d', time.gmtime(time.time() - 120 * 86400))}/{day}",
                        query={"eo:cloud_cover": {"lt": 20}},
                        sortby=[{"field": "properties.datetime", "direction": "desc"}])
    item = next(search.items())
    p = item.properties
    return {"satellite_scene_date": item.datetime.date().isoformat(), "cloud_cover_pct": p.get("eo:cloud_cover"),
            "scene_vegetation_pct": p.get("s2:vegetation_percentage"),
            "scene_water_pct": p.get("s2:water_percentage"), "satellite_source": "planetary_computer"}

def fetch_sentinel_stats(feats):
    offline = {"satellite_scene_date": "unavailable", "cloud_cover_pct": None, "scene_vegetation_pct": None,
               "scene_water_pct": None, "satellite_source": "offline"}
    if not feats:
        return offline
    try:
        return search_scene(bbox_of(feats), time.strftime("%Y-%m-%d", time.gmtime()))
    except Exception:
        return offline  # failures are not cached

@app.post("/chat")
def chat(req: ChatRequest):
    start = time.perf_counter()
    drawn = drawn_sql(req.drawn_geojson) if req.drawn_geojson else None
    prompt = f"Question: {req.query}"
    if drawn:
        prompt += ("\nThe user drew an area. Restrict results with ST_Intersects(geom, {{DRAWN}}). "
                   "Write the token {{DRAWN}} literally; it is already a geometry in EPSG:4326.")
    error, sql = "", ""
    for attempt in range(3):
        raw = ask_llm(prompt + error)
        try:
            out = json.loads(raw)
            sql = out["sql"].strip()
            if drawn:
                if "{{DRAWN}}" not in sql:
                    raise ValueError("SQL must filter with {{DRAWN}}")
                sql = sql.replace("{{DRAWN}}", drawn)
            feats = run_sql(sql)
            break
        except Exception as ex:
            error = f"\nYour previous reply failed.\nReply: {raw}\nError: {ex}\nFix it."
    else:
        raise HTTPException(422, f"No valid SQL after 2 retries. Last SQL: {sql}")

    area = area_sqkm(feats)
    ndvi = [f["properties"]["ndvi_baseline"] for f in feats if f["properties"].get("ndvi_baseline") is not None]
    metrics = {"feature_count": len(feats), "total_area_sqkm": area,
               "mean_ndvi": round(sum(ndvi) / len(ndvi), 3) if ndvi else None,
               "ndvi_source": "seeded demo baseline", **fetch_sentinel_stats(feats)}
    capped = f" Results are capped at {MAX_ROWS} rows." if len(feats) == MAX_ROWS else ""
    return {"answer": f"Found {len(feats)} features ({area} km² polygon area). {out.get('explanation', '')}{capped}",
            "sql": sql, "retries": attempt, "latency_ms": int((time.perf_counter() - start) * 1000),
            "geojson": {"type": "FeatureCollection", "features": feats}, "metrics": metrics}

@app.get("/layers")
def layers():
    return {"type": "FeatureCollection", "features": run_sql(
        "SELECT name, zone_type, area_sqkm, ST_AsGeoJSON(geom) AS geojson FROM admin_boundaries")}

@app.get("/features")
def features():
    return {"type": "FeatureCollection", "features": run_sql("""
        SELECT name, 'land_use_zones' AS layer, COALESCE(crop_type, category) AS type,
               ndvi_baseline AS ndvi, ST_AsGeoJSON(geom) AS geojson FROM land_use_zones
        UNION ALL SELECT name, 'water_bodies', water_type, NULL, ST_AsGeoJSON(geom) FROM water_bodies
        UNION ALL SELECT name, 'infrastructure', infra_type, NULL, ST_AsGeoJSON(geom) FROM infrastructure""", limit=20000)}