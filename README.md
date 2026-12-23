# GeoCopilot AI

Ask spatial questions about Wardha, Maharashtra in plain language.

```
 React + Leaflet (5173)
   | POST /chat {query, drawn_geojson}
   v
 FastAPI (8000) --schema + rules--> Gemini --> SQL (JSON)
   |                                  ^
   |  SELECT-only check, execute -----+ error fed back, max 2 retries
   v
 DuckDB spatial (read-only) --> GeoJSON --> STAC search (Planetary Computer)
   v
 answer + SQL + metrics + map features
```

## Quickstart (Python 3.10–3.13, Node 18+)

First copy `backend/.env.example` to `backend/.env` and set `GEMINI_API_KEY`. Then:

```bash
# 1. Install and seed
cd backend && python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && python seed_data.py
# 2. API (same terminal)
uvicorn main:app --port 8000
# 3. UI (new terminal, from geo-copilot/)
cd frontend && npm install && npm run dev
```

Windows PowerShell: activate with `.venv\Scripts\Activate.ps1` and run the commands one per line.
Evaluate with the API running: `python eval.py`.

The first seed needs internet to download the DuckDB spatial extension.

## Architecture

- **Spatial SQL**: the model only writes SQL. DuckDB computes the features and areas, so numbers come from queries. Execution is deterministic; SQL generation is not, so read the SQL shown with each answer.
- **Guardrails**: one SELECT statement, read-only database, external file and network access disabled, drawn polygon rebuilt from validated numbers.
- **Self-correction**: parse or execution errors go back to the model, up to 2 retries. This catches SQL that fails, not SQL that runs but answers the wrong question.
- **STAC**: finds the latest Sentinel-2 scene (under 20% cloud, last 120 days) for the result bounding box. If offline, it reports "unavailable" rather than inventing a date.

## Data honesty

- Boundaries, land use, infrastructure and base water features are **synthetic** and marked "(demo)". OSM rivers and canals are added when Overpass responds.
- **Mean NDVI is the seeded baseline, not a satellite measurement.** Real NDVI means reading bands B04 and B08 of the scene and clipping to each polygon.
- Vegetation and water percentages describe the whole Sentinel-2 scene, not your area.
- "Flood-prone" means within 500 m of a river. It is not a hazard model.
