import { useEffect, useRef, useState } from "react";
import { MapContainer, TileLayer, GeoJSON, Polygon, Polyline, CircleMarker, useMap, useMapEvents } from "react-leaflet";
import L, { LatLngTuple } from "leaflet";
import type { Feature, FeatureCollection } from "geojson";
import { Copy, Check, Layers, Loader2, PenTool, Send, X } from "lucide-react";

import Explorer from "./Explorer";

const API = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";
const PROMPTS = [
  "Find agricultural zones within 5 km of major water bodies",
  "Calculate total area of low-NDVI (<0.35) cropland",
  "Show infrastructure intersecting flood-prone zones near rivers",
  "Analyze vegetation and water resources inside my drawn area",
];
type Result = {
  answer: string; sql: string; retries: number; latency_ms: number; geojson: FeatureCollection;
  metrics: { feature_count: number; total_area_sqkm: number; mean_ndvi: number | null; satellite_scene_date: string;
    scene_vegetation_pct: number | null; scene_water_pct: number | null };
};
type Msg = { query: string; result?: Result; error?: string };

const colors: Record<string, string> = { water_bodies: "#4cc3d9", land_use_zones: "#ff5fd2", infrastructure: "#e8b44c" };
const style = (f?: Feature) => {
  const color = colors[f?.properties?.layer] ?? "#d7e3ea";
  return { color, weight: 2.5, fillColor: color, fillOpacity: 0.3 };
};

function popup(f: Feature) {
  const el = document.createElement("div");
  Object.entries(f.properties ?? {}).forEach(([k, v]) => {
    const row = el.appendChild(document.createElement("div"));
    row.textContent = `${k}: ${String(v ?? "n/a").replace(" (demo)", "")}`;
  });
  return el;
}
const onEach = (f: Feature, layer: L.Layer) => {
  const tip = document.createElement("span");
  tip.textContent = String(f.properties?.name ?? "Feature").replace(" (demo)", "");
  layer.bindTooltip(tip, { sticky: true }).bindPopup(popup(f));
};

function Fit({ data }: { data: FeatureCollection | null }) {
  const map = useMap();
  useEffect(() => {
    if (!data?.features.length) return;
    const bounds = L.geoJSON(data).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
  }, [data, map]);
  return null;
}
function Clicks({ active, add }: { active: boolean; add: (p: LatLngTuple) => void }) {
  const map = useMapEvents({ click: (e) => active && add([e.latlng.lat, e.latlng.lng]) });
  useEffect(() => {
    active ? map.doubleClickZoom.disable() : map.doubleClickZoom.enable();
    map.getContainer().classList.toggle("drawing", active);
  }, [active, map]);
  return null;
}

function Answer({ r }: { r: Result }) {
  const [copied, setCopied] = useState(false);
  const m = r.metrics;
  const copy = () => navigator.clipboard.writeText(r.sql).then(() => setCopied(true));
  const cells = [["Features found", m.feature_count], ["Total area km²", m.total_area_sqkm],
    ["Mean NDVI (sample)", m.mean_ndvi ?? "n/a"], ["Satellite date", m.satellite_scene_date]];
  return (
    <div className="space-y-3">
      <p className="leading-relaxed">{r.answer}</p>
      <dl className="grid grid-cols-2 gap-px bg-line border border-line">
        {cells.map(([k, v]) => (
          <div key={k} className="bg-ink p-2"><dt className="text-xs text-slate-400">{k}</dt><dd className="text-lg text-water">{v}</dd></div>
        ))}
      </dl>
      {m.scene_vegetation_pct != null && (
        <p className="text-xs text-slate-400">Whole scene: {m.scene_vegetation_pct.toFixed(1)}% vegetation, {m.scene_water_pct?.toFixed(1)}% water</p>
      )}
      <details className="text-xs">
        <summary className="cursor-pointer text-slate-300">Executed Spatial SQL ({r.retries} retries, {r.latency_ms} ms)</summary>
        <button onClick={copy} className="my-2 flex items-center gap-1 text-water">{copied ? <Check size={14} /> : <Copy size={14} />}{copied ? "Copied" : "Copy"}</button>
        <pre className="overflow-auto bg-black/40 p-2 whitespace-pre-wrap">{r.sql}</pre>
      </details>
    </div>
  );
}

export default function App() {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [base, setBase] = useState<FeatureCollection | null>(null);
  const [data, setData] = useState<FeatureCollection | null>(null);
  const [version, setVersion] = useState(0);
  const [points, setPoints] = useState<LatLngTuple[]>([]);
  const [drawing, setDrawing] = useState(false);
  const [satellite, setSatellite] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const area = !drawing && points.length >= 3;

  useEffect(() => {
    fetch(`${API}/layers`).then((r) => (r.ok ? r.json() : Promise.reject())).then(setBase)
      .catch(() => setMsgs([{ query: "Loading map layers", error: "Backend not reachable. Start uvicorn and reload." }]));
  }, []);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy]);

  async function send(query: string) {
    if (!query.trim() || busy) return;
    if (/drawn/i.test(query) && !area) {
      setMsgs((m) => [...m, { query, error: "Draw an area on the map and press Finish area, then ask again." }]);
      return;
    }
    setBusy(true); setInput("");
    const ring = points.map(([lat, lng]) => [lng, lat]);
    const drawn_geojson = area ? { type: "Polygon", coordinates: [[...ring, ring[0]]] } : null;
    try {
      const res = await fetch(`${API}/chat`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, drawn_geojson }) });
      const body = await res.json();
      if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Request was rejected");
      setMsgs((m) => [...m, { query, result: body }]);
      setData(body.geojson); setVersion((v) => v + 1);
    } catch (e) {
      setMsgs((m) => [...m, { query, error: (e as Error).message }]);
    } finally { setBusy(false); }
  }

  const toggleDraw = () => { if (!drawing) setPoints([]); else if (points.length < 3) setPoints([]); setDrawing(!drawing); };
  const button = "flex items-center gap-2 border border-line bg-panel px-3 py-2 text-sm hover:border-water";

  return (
    <div className="h-full flex flex-col md:flex-row bg-ink text-slate-100">
      <aside className="md:w-[38%] h-1/2 md:h-full flex flex-col border-r border-line min-h-0">
        <header className="p-4 border-b border-line">
          <h1 className="text-2xl font-semibold">GeoCopilot AI</h1>
          <span className="text-xs text-water border border-line px-2 py-0.5">DuckDB Spatial + Sentinel-2 STAC</span>
          <div className="mt-3 flex flex-wrap gap-2">
            {PROMPTS.map((p) => <button key={p} disabled={busy} onClick={() => send(p)} className="text-left text-xs border border-line px-2 py-1 hover:border-crop">{p}</button>)}
          </div>
        </header>
        <div className="flex-1 overflow-y-auto p-4 space-y-5 text-sm">
          {!msgs.length && <p className="text-slate-400">Ask about water, cropland or infrastructure around Wardha, or pick a prompt above. This demo uses sample data.</p>}
          {msgs.map((m, i) => (
            <div key={i} className="space-y-2">
              <p className="border-l-2 border-crop pl-3 font-medium">{m.query}</p>
              {m.result ? <Answer r={m.result} /> : <p role="alert" className="text-red-300">{m.error}</p>}
            </div>
          ))}
          {busy && <p className="flex gap-2 text-water"><Loader2 size={16} className="animate-spin" />Running spatial query</p>}
          <div ref={end} />
        </div>
        <div className="p-3 border-t border-line space-y-2">
          {area && <button onClick={() => setPoints([])} className="flex items-center gap-1 rounded-full bg-crop text-ink text-xs px-3 py-1"><X size={12} />Clear Drawn Area</button>}
          <div className="flex gap-2">
            <input value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send(input)}
              placeholder="Ask a spatial question" aria-label="Spatial question" className="flex-1 bg-panel border border-line px-3 py-2 text-sm outline-none focus:border-water" />
            <button onClick={() => send(input)} disabled={busy} aria-label="Send" className={button}><Send size={16} /></button>
          </div>
        </div>
      </aside>
      <main className="md:w-[62%] h-1/2 md:h-full relative">
        <MapContainer center={[20.7453, 78.6022]} zoom={12} className="h-full w-full">
          {satellite
            ? <TileLayer key="sat" url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}" attribution="Tiles © Esri" />
            : <TileLayer key="dark" url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}" maxNativeZoom={16} attribution="Tiles © Esri" />}
          {base && <GeoJSON data={base} interactive={false} style={{ color: "#7b96a6", weight: 1, fill: false, dashArray: "4" }} />}
          {data && <GeoJSON key={`${version}-${drawing}`} data={data} style={style} interactive={!drawing} onEachFeature={onEach}
            pointToLayer={(f, ll) => L.circleMarker(ll, { radius: 7, ...style(f) })} />}
          {drawing ? <Polyline positions={points} pathOptions={{ color: "#e8b44c", dashArray: "6" }} />
            : area && <Polygon positions={points} interactive={false} pathOptions={{ color: "#e8b44c", fillOpacity: 0.08 }} />}
          {drawing && points.map((p, i) => <CircleMarker key={i} center={p} radius={4} pathOptions={{ color: "#e8b44c" }} />)}
          <Clicks active={drawing} add={(p) => setPoints((s) => (s.length < 199 ? [...s, p] : s))} />
          <Fit data={data} />
          <Explorer drawing={drawing} />
        </MapContainer>
        <div className="absolute top-3 right-3 z-[1000] flex gap-2">
          <button onClick={toggleDraw} className={button}><PenTool size={14} />{!drawing ? "Draw area" : points.length >= 3 ? "Finish area" : "Cancel"}</button>
          <button onClick={() => setSatellite(!satellite)} className={button}><Layers size={14} />{satellite ? "Dark map" : "Satellite"}</button>
        </div>
      </main>
    </div>
  );
}