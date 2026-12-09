/** Phép tính thuần cho phần "kể chuyện" của trang chủ / lịch sử (không truy vấn; kiểm ở tests/story.spec.ts). */

export type Day = { day: string; mm: number; wet?: number };
export type State = "storm" | "rain" | "showers" | "dry";
export type Region = "north" | "south" | "east" | "west" | "central";

// tâm vùng như rainfall.common.nea_forecast.REGION_CENTROIDS (vùng dự báo 24 giờ của NEA)
export const REGION_CENTROIDS: Record<Region, [number, number]> = {
  west: [1.35735, 103.7], east: [1.35735, 103.94], central: [1.35735, 103.82], south: [1.29587, 103.82], north: [1.41803, 103.82],
};

export function nearestRegion(lat: number, lon: number): Region {
  let best: Region = "central", d = Infinity;
  for (const [r, [la, lo]] of Object.entries(REGION_CENTROIDS) as [Region, [number, number]][]) {
    const x = (la - lat) ** 2 + (lo - lon) ** 2;
    if (x < d) { d = x; best = r; }
  }
  return best;
}

/** Tỷ lệ trạm có mưa 1 giờ > 0 theo vùng; vùng "đang mưa" khi ≥ 30 % trạm của vùng có mưa. */
export function regionsRaining(rows: { lat: number; lon: number; rain_1h: number; stale?: boolean }[]) {
  const acc = new Map<Region, [number, number]>();
  for (const r of rows) {
    if (r.stale) continue;
    const g = nearestRegion(r.lat, r.lon);
    const a = acc.get(g) ?? [0, 0];
    acc.set(g, [a[0] + (r.rain_1h > 0 ? 1 : 0), a[1] + 1]);
  }
  return [...acc.entries()].map(([region, [w, n]]) => ({ region, frac: w / n, n }))
    .filter((x) => x.frac >= 0.3).sort((a, b) => b.frac - a.frac);
}

/** Trạng thái hiển thị: có cảnh báo → giông; ≥ 40 % trạm mưa → mưa; có trạm mưa → mưa rào; còn lại khô. */
export function heroState(fracRaining: number, activeAlerts: number): State {
  if (activeAlerts > 0) return "storm";
  if (fracRaining >= 0.4) return "rain";
  if (fracRaining > 0) return "showers";
  return "dry";
}

/** Mưa từ đầu tháng tới ngày dữ liệu cuối cùng, so với trung bình CÙNG KỲ (cùng tháng, ngày 1 → cùng ngày) các năm trước
 *  có đủ ngày (≥ 90 % số ngày). */
export function monthToDate(days: Day[]) {
  if (!days.length) return null;
  const last = days.reduce((a, r) => (r.day > a ? r.day : a), days[0].day);   // không phụ thuộc thứ tự đầu vào
  const [y, m, d] = last.split("-").map(Number);
  const key = (s: string) => s.split("-").map(Number);
  const per = new Map<number, { sum: number; n: number }>();
  for (const r of days) {
    const [yy, mm, dd] = key(r.day);
    if (mm !== m || dd > d) continue;
    const a = per.get(yy) ?? { sum: 0, n: 0 };
    per.set(yy, { sum: a.sum + r.mm, n: a.n + 1 });
  }
  const cur = per.get(y);
  const past = [...per.entries()].filter(([yy, a]) => yy !== y && a.n >= d * 0.9).map(([, a]) => a.sum);
  if (!cur || !past.length) return null;
  const avg = past.reduce((a, b) => a + b, 0) / past.length;
  return { year: y, month: m, lastDay: last, sum: cur.sum, avg, ratio: avg > 0 ? cur.sum / avg : null, nYears: past.length,
           rankWetter: past.filter((v) => v > cur.sum).length };
}

/** Con số trong năm của ngày cuối: ngày mưa lớn nhất, số ngày mưa (TB ≥ 1 mm), đợt khô dài nhất (TB < 1 mm liên tiếp). */
export function yearRecords(days: Day[]) {
  if (!days.length) return null;
  const y = days[days.length - 1].day.slice(0, 4);
  const ys = days.filter((r) => r.day.startsWith(y));
  let wettest = ys[0], run = 0, best = 0, bestEnd = ys[0].day, cur = 0;
  for (const r of ys) {
    if (r.mm > wettest.mm) wettest = r;
    if (r.mm < 1) { run++; if (run > best) { best = run; bestEnd = r.day; } } else run = 0;
  }
  // đợt khô đang diễn ra (tính tới ngày cuối)
  for (let i = ys.length - 1; i >= 0 && ys[i].mm < 1; i--) cur++;
  return { year: Number(y), wettest, wetDays: ys.filter((r) => r.mm >= 1).length, nDays: ys.length,
           longestDry: best, longestDryEnd: bestEnd, currentDry: cur };
}

/** Trạng thái biểu tượng cho một ngày dự báo (trung bình toàn đảo): P(≥25) ≥ 25 % → giông; P(≥10) ≥ 40 % → mưa; P(≥1) ≥ 35 % → mưa rào. */
export function forecastState(p1: number, p10: number | null, p25: number | null): State {
  if ((p25 ?? 0) >= 0.25) return "storm";
  if ((p10 ?? 0) >= 0.4) return "rain";
  if (p1 >= 0.35) return "showers";
  return "dry";
}

/** Đêm theo giờ Singapore (19:00–06:59). */
export const isNightHour = (h: number) => h >= 19 || h < 7;
export const sgtHour = (d = new Date()) => (d.getUTCHours() + 8) % 24;
