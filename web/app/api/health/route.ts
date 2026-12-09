import { query } from "@/lib/db";

export const dynamic = "force-dynamic";

/** Kiểm tra sống cho Uptime Kuma: kết nối Postgres được và dữ liệu không quá cũ. */
export async function GET() {
  try {
    const [f] = await query<{ obs: string | null; cycle: string | null }>(
      "SELECT obs_latest_event AS obs, last_ok_cycle AS cycle FROM web.ops_freshness");
    const obsAgeMin = f.obs ? (Date.now() - new Date(f.obs).getTime()) / 60000 : null;
    const ok = obsAgeMin != null && obsAgeMin < 60;
    return Response.json({ ok, obs_latest_event: f.obs, obs_age_min: obsAgeMin && Math.round(obsAgeMin), last_ok_cycle: f.cycle },
      { status: ok ? 200 : 503 });
  } catch (e) {
    return Response.json({ ok: false, error: String(e) }, { status: 503 });
  }
}
