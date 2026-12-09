import { alertsRecent, latest } from "@/lib/queries";

export const dynamic = "force-dynamic";

/** Mưa mới nhất của mọi trạm + cảnh báo đang diễn ra (trang /now và trang chủ làm mới mỗi 60 giây). */
export async function GET() {
  const [rows, alerts] = await Promise.all([latest(), alertsRecent()]);
  return Response.json({ latest: rows, alerts: alerts.filter((a) => a.active) }, { headers: { "Cache-Control": "no-store" } });
}
