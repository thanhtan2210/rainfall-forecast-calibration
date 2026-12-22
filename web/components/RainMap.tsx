"use client";
import * as maplibregl from "maplibre-gl";
import { useEffect, useRef } from "react";
import { useRouter } from "@/i18n/navigation";
import { SEQ_HEX } from "@/lib/format";

export type MapPoint = {
  id: string; name: string; lat: number; lon: number;
  v: number | null;          // giá trị tô màu (null = không có số liệu → xám)
  label: string;             // dòng hiện khi rê chuột
  ring?: "heavy" | "very_heavy" | null;
  muted?: boolean;           // trạm im lặng / độ tin cậy thấp → mờ
};

const STYLE = "https://tiles.openfreemap.org/styles/positron";
const RING = { heavy: "#ec835a", very_heavy: "#d03b3b" }; // status serious / critical (kèm nhãn trong chú giải)

function toGeoJSON(points: MapPoint[]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: points.map((p) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [p.lon, p.lat] },
      properties: { id: p.id, name: p.name, v: p.v ?? -1, label: p.label, ring: p.ring ?? "", muted: p.muted ? 1 : 0 },
    })),
  };
}

/** Khung nhìn bản đồ; mặc định Singapore. */
export type MapView = { center: [number, number]; zoom: number; minZoom: number; maxZoom: number };
export const SG_VIEW: MapView = { center: [103.82, 1.355], zoom: 10.2, minZoom: 9, maxZoom: 15 };
export const VN_VIEW: MapView = { center: [106.5, 15.8], zoom: 4.6, minZoom: 4, maxZoom: 11 };

/** Bản đồ chấm trạm, tô màu theo thang xanh 7 bậc (breaks); bấm vào trạm → trang chi tiết trạm (nếu linkStations; đường dẫn = stationPath + id). */
export default function RainMap({ points, breaks, height = 460, linkStations = true, view = SG_VIEW, stationPath = "/station/" }:
  { points: MapPoint[]; breaks: number[]; height?: number; linkStations?: boolean; view?: MapView; stationPath?: string }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const router = useRouter();

  useEffect(() => {
    if (!el.current) return;
    // worker của MapLibre 6 (ESM): webpack không tự đóng gói được → file copy vào public/ lúc build (npm run copyworker)
    maplibregl.setWorkerUrl("/maplibre-gl-worker.mjs");
    const m = new maplibregl.Map({
      container: el.current, style: STYLE, center: view.center, zoom: view.zoom, minZoom: view.minZoom, maxZoom: view.maxZoom,
      attributionControl: { compact: true }, cooperativeGestures: false,
    });
    map.current = m;
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10 });
    m.on("load", () => {
      m.addSource("st", { type: "geojson", data: toGeoJSON(points) });
      const steps: (number | string)[] = [];
      breaks.forEach((b, i) => steps.push(b, SEQ_HEX[i + 1]));
      m.addLayer({
        id: "st-ring", type: "circle", source: "st", filter: ["!=", ["get", "ring"], ""],
        paint: { "circle-radius": 12, "circle-color": "rgba(0,0,0,0)", "circle-stroke-width": 3,
                 "circle-stroke-color": ["match", ["get", "ring"], "very_heavy", RING.very_heavy, RING.heavy] },
      });
      m.addLayer({
        id: "st", type: "circle", source: "st",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 5, 9, 6, 12, 9, 15, 13],
          "circle-color": ["case", ["<", ["get", "v"], 0], "#c3c2b7", ["step", ["get", "v"], SEQ_HEX[0], ...steps]],
          "circle-stroke-width": 2, "circle-stroke-color": "#fcfcfb",
          "circle-opacity": ["case", ["==", ["get", "muted"], 1], 0.45, 1],
        },
      });
      m.on("mousemove", "st", (e) => {
        const f = e.features?.[0];
        if (!f) return;
        m.getCanvas().style.cursor = linkStations ? "pointer" : "";
        const p = f.properties as { name: string; label: string };
        popup.setLngLat((f.geometry as GeoJSON.Point).coordinates as [number, number])
          .setHTML(`<div style="font:13px system-ui"><b>${p.name}</b><br/>${p.label}</div>`).addTo(m);
      });
      m.on("mouseleave", "st", () => { m.getCanvas().style.cursor = ""; popup.remove(); });
      if (linkStations) m.on("click", "st", (e) => {
        const id = e.features?.[0]?.properties?.id;
        if (id) router.push(`${stationPath}${id}`);
      });
    });
    return () => { m.remove(); map.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => { // cập nhật dữ liệu (làm mới live, đổi ngày / ngưỡng) mà không dựng lại bản đồ
    const src = map.current?.getSource("st") as maplibregl.GeoJSONSource | undefined;
    src?.setData(toGeoJSON(points));
  }, [points]);

  return <div ref={el} style={{ height }} className="w-full overflow-hidden rounded-xl border border-line" />;
}
