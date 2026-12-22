import { vnCsvDaily, vnCsvForecast } from "@/lib/queries_vn";

export const dynamic = "force-dynamic";

const cell = (v: unknown) => {
  if (v == null) return "";
  const s = v instanceof Date ? v.toISOString() : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

/** CSV Việt Nam: ?type=forecast (bản tin mới nhất, mọi trạm, mọi hạn và ngưỡng) | daily&station=48820 (mưa ngày từ 2024). */
export async function GET(req: Request) {
  const p = new URL(req.url).searchParams;
  const type = p.get("type");
  const st = p.get("station") ?? "";
  if (type === "daily" && !/^\d{5}$/.test(st)) return new Response("station?", { status: 400 });
  const rows = type === "forecast" ? await vnCsvForecast() : type === "daily" ? await vnCsvDaily(st) : null;
  if (!rows) return new Response("type?", { status: 400 });
  const cols = rows.length ? Object.keys(rows[0]) : [];
  const body = [cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\n") + "\n";
  const name = `rainline-vn-${type}${type === "daily" ? "-" + st : ""}.csv`;
  return new Response(body, { headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="${name}"`,
    "Cache-Control": "no-store" } });
}
