import { replay5min, stations } from "@/lib/queries";

export const dynamic = "force-dynamic";

/** Mưa 5 phút mọi trạm trong h giờ qua (1–6), dạng gọn cho phát lại: mốc thời gian + ma trận giá trị theo trạm. */
export async function GET(req: Request) {
  const h = Math.min(6, Math.max(1, Number(new URL(req.url).searchParams.get("h")) || 3));
  const [rows, st] = await Promise.all([replay5min(h), stations()]);
  const times = [...new Set(rows.map((r) => r.t))].sort();
  const ti = new Map(times.map((t, i) => [t, i]));
  const vals: Record<string, (number | null)[]> = {};
  for (const r of rows) (vals[r.station_id] ??= Array(times.length).fill(null))[ti.get(r.t)!] = r.mm;
  return Response.json({
    times,
    stations: st.filter((s) => vals[s.station_id]).map((s) => ({ ...s, v: vals[s.station_id] })),
  }, { headers: { "Cache-Control": "no-store" } });
}
