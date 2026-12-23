import { useEffect, useState } from "react";
import { GeoJSON, Pane, useMap, useMapEvents } from "react-leaflet";
import L from "leaflet";
import type { Feature, FeatureCollection } from "geojson";

const API = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";
const LAYERS = [
  { id: "land_use_zones", label: "Land use", color: "#8fca6b" },
  { id: "water_bodies", label: "Water", color: "#4cc3d9" },
  { id: "infrastructure", label: "Infrastructure", color: "#e8b44c" },
];

function styleOf(f?: Feature): L.PathOptions {
  const p = f?.properties ?? {};
  let color = LAYERS.find((l) => l.id === p.layer)?.color ?? "#d7e3ea";
  if (p.ndvi != null) color = p.ndvi < 0.35 ? "#d9785b" : p.ndvi < 0.5 ? "#d8cf5e" : "#5fbf6a";
  return { color, fillColor: color, weight: p.layer === "land_use_zones" ? 1 : 3, fillOpacity: 0.25 };
}

export default function Explorer({ drawing }: { drawing: boolean }) {
  const map = useMap();
  const [all, setAll] = useState<FeatureCollection | null>(null);
  const [on, setOn] = useState<Record<string, boolean>>({ land_use_zones: true, water_bodies: true, infrastructure: true });
  const [pos, setPos] = useState("");
  const [panel, setPanel] = useState<HTMLDivElement | null>(null);
  useMapEvents({ mousemove: (e) => setPos(`${e.latlng.lat.toFixed(4)}, ${e.latlng.lng.toFixed(4)}`) });

  useEffect(() => {
    fetch(`${API}/features`).then((r) => (r.ok ? r.json() : Promise.reject())).then(setAll).catch(() => setAll(null));
  }, []);
  useEffect(() => {
    if (!panel) return;
    L.DomEvent.disableClickPropagation(panel);
    L.DomEvent.disableScrollPropagation(panel);
  }, [panel]);

  const onEach = (f: Feature, layer: L.Layer) => {
    const path = layer as L.Path;
    const box = document.createElement("div");
    Object.entries(f.properties ?? {}).forEach(([k, v]) => {
      if (v != null) box.appendChild(document.createElement("div")).textContent = `${k}: ${String(v).replace(" (demo)", "")}`;
    });
    const tip = document.createElement("span");
    tip.textContent = String(f.properties?.name).replace(" (demo)", "");
    path.bindTooltip(tip, { sticky: true }).bindPopup(box);
    path.on({
      mouseover: () => path.setStyle({ weight: 5, fillOpacity: 0.6 }),
      mouseout: () => path.setStyle(styleOf(f)),
      click: () => {
        if ("getBounds" in path) map.fitBounds((path as L.Polyline).getBounds(), { maxZoom: 14 });
        else map.setView((path as L.CircleMarker).getLatLng(), 14);
      },
    });
  };

  return (
    <>
      <Pane name="explore" style={{ zIndex: 350 }}>
        {all && LAYERS.filter((l) => on[l.id]).map((l) => (
          <GeoJSON key={`${l.id}-${drawing}`} interactive={!drawing} style={styleOf} onEachFeature={onEach}
            data={{ type: "FeatureCollection", features: all.features.filter((f) => f.properties?.layer === l.id) } as FeatureCollection}
            pointToLayer={(f, ll) => L.circleMarker(ll, { radius: 7, pane: "explore", ...styleOf(f) })} />
        ))}
      </Pane>
      <div ref={setPanel} className="absolute bottom-6 left-3 z-[1000] bg-panel/95 border border-line p-3 text-xs text-slate-100 space-y-2">
        {LAYERS.map((l) => (
          <label key={l.id} className="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" checked={on[l.id]} onChange={() => setOn({ ...on, [l.id]: !on[l.id] })} />
            <span className="h-2 w-4" style={{ background: l.color }} />{l.label}
          </label>
        ))}
        <p className="text-slate-300">Uses sample data for demonstration</p>
        <p>NDVI (sample): <span style={{ color: "#d9785b" }}>low</span>, <span style={{ color: "#d8cf5e" }}>medium</span>, <span style={{ color: "#5fbf6a" }}>high</span></p>
        <button onClick={() => map.setView([20.7453, 78.6022], 12)} className="border border-line px-2 py-1 hover:border-water">Reset view</button>
        {pos && <p className="text-slate-400">{pos}</p>}
      </div>
    </>
  );
}