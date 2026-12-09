/** Số liệu trên web = SQL độc lập viết tay trên bảng serving.* (không qua view web.*). Cần RF_PG_READER_DSN.
 *  Chạy: npm run test:data (Playwright test runner, không trình duyệt; --conditions=react-server để "server-only" rỗng). */
import { expect, test } from "@playwright/test";
import { pool, query } from "@/lib/db";
import * as q from "@/lib/queries";

const enabled = !!process.env.RF_PG_READER_DSN;
const close = (a: number | null | undefined, b: number | null | undefined, tol = 1e-9) => expect(Math.abs((a ?? 0) - (b ?? 0))).toBeLessThan(tol);

test.describe("truy vấn của web khớp SQL độc lập", () => {
  test.skip(!enabled, "cần RF_PG_READER_DSN");
  test.afterAll(() => pool.end());

  test("trang chủ: số trạm đang mưa (1 giờ, trạm không im lặng)", async () => {
    const rows = await q.latest();
    const web = rows.filter((r) => !r.stale && r.rain_1h > 0).length;
    const [m] = await query<{ n: number }>(`
      SELECT count(*) AS n FROM serving.obs_latest o JOIN serving.dim_station USING (station_id)
      WHERE o.rain_1h > 0 AND o.event_time >= (SELECT max(event_time) FROM serving.obs_latest) - interval '60 minutes'`);
    expect(web).toBe(m.n);
  });

  test("dự báo toàn đảo hạn 1 = trung bình P của CURRENT (latest, lần phát hành mới nhất, trạm hoạt động)", async () => {
    const d1 = (await q.islandForecast()).find((r) => r.lead_d === 1)!;
    const [m] = await query<{ p: number; n: number }>(`
      WITH cur AS (SELECT model_version mv FROM serving.model_registry WHERE role = 'current'),
           i AS (SELECT max(issue_date_sgt) d FROM serving.forecast, cur WHERE model_version = cur.mv AND selection = 'latest')
      SELECT avg(f.p_ge_1) p, count(*) n FROM serving.forecast f, cur, i
      WHERE f.model_version = cur.mv AND f.selection = 'latest' AND f.issue_date_sgt = i.d AND f.lead_d = 1 AND f.station_active
        AND f.station_id IN (SELECT station_id FROM serving.dim_station)`);
    close(d1.p_ge_1, m.p);
    expect(d1.n_stations).toBe(m.n);
  });

  test("trạm: mưa 30 ngày của 3 trạm mẫu", async () => {
    for (const id of ["S06", "S24", "S50"]) {
      const web = await q.stationDaily(id);
      const m = await query<{ day: string; mm: number }>(`
        SELECT day_sgt::text AS day, rain_mm AS mm FROM serving.obs_daily WHERE station_id = $1
          AND day_sgt BETWEEN (now() AT TIME ZONE 'Asia/Singapore')::date - 30 AND (now() AT TIME ZONE 'Asia/Singapore')::date ORDER BY 1`, [id]);
      expect(web.map((r) => [r.day, r.mm])).toEqual(m.map((r) => [r.day, r.mm]));
    }
  });

  test("lịch sử: mưa tháng toàn đảo = trung bình trạm (tháng đủ ≥ 20 ngày nhãn)", async () => {
    const web = await q.historyMonthly("island");
    const pick = web.find((r) => r.year === 2024 && r.month === 12)!;
    const [m] = await query<{ v: number }>(
      "SELECT avg(rain_mm) v FROM serving.history_station_month WHERE year = 2024 AND month = 12 AND n_days >= 20");
    close(pick.rain_mm, m.v, 1e-6);
  });

  test("độ tin cậy: BSS cùng giai đoạn của dự báo web, hạn 1", async () => {
    const reg = await q.registry();
    const src = reg.find((r) => r.role === "current")!.model_version + "_latest";
    const web = (await q.skillSamePeriod()).find((r) => r.source === src && r.lead_d === 1)!;
    const [m] = await query<{ b: number }>(
      "SELECT 1 - avg(brier) / avg(brier_clim) b FROM serving.score WHERE source = $1 AND lead_d = 1", [src]);
    close(web.bss, m.b, 1e-9);
  });

  test("độ tin cậy: một ô reliability (CURRENT latest, hạn 1, khoảng 50–60 %, toàn bộ, gộp mùa)", async () => {
    const reg = await q.registry();
    const src = reg.find((r) => r.role === "current")!.model_version + "_latest";
    const cell = (await q.reliability("all")).find((r) => r.source === src && r.lead_d === 1 && r.season == null && r.bin === 5);
    const [m] = await query<{ n: number; f: number }>(
      "SELECT count(*) n, avg(y_ge_1) f FROM serving.score WHERE source = $1 AND lead_d = 1 AND p_ge_1 >= 0.5 AND p_ge_1 < 0.6", [src]);
    expect(cell?.n ?? 0).toBe(m.n);
    if (cell) close(cell.freq, m.f);
  });
});
