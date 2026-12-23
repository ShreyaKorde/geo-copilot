# GeoCopilot AI

<img width="1912" height="900" alt="Screenshot 2026-12-23 132652" src="https://github.com/user-attachments/assets/1c4ad8b5-07e4-4a68-8552-767ccfa6db96" />

<img width="1207" height="601" alt="Screenshot 2026-12-23 132336" src="https://github.com/user-attachments/assets/1a023fae-34d3-4164-9191-7faf1f13c367" />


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


