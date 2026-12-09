import { csv5min, csvDaily, csvForecast } from "@/lib/queries";

export const dynamic = "force-dynamic";

const cell = (v: unknown) => {
  if (v == null) return "";
  const s = v instanceof Date ? v.toISOString() : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

/** Tải CSV: ?type=forecast (dự báo hiện tại mọi trạm) | daily&station=S06 (mưa ngày) | 5min&station=S06 (7 ngày gần nhất). */
export async function GET(req: Request) {
  const p = new URL(req.url).searchParams;
  const type = p.get("type");
  const st = (p.get("station") ?? "").toUpperCase();
  if (type !== "forecast" && !/^[A-Z0-9]{1,8}$/.test(st)) return new Response("station?", { status: 400 });
  const rows = type === "forecast" ? await csvForecast() : type === "daily" ? await csvDaily(st) : type === "5min" ? await csv5min(st) : null;
  if (!rows) return new Response("type?", { status: 400 });
  const cols = rows.length ? Object.keys(rows[0]) : [];
  const body = [cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\n") + "\n";
  const name = `rainline-${type}${type === "forecast" ? "" : "-" + st}.csv`;
  return new Response(body, { headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="${name}"`,
    "Cache-Control": "no-store" } });
}
