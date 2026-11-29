/** Dự báo bằng lời và dòng thời gian mưa (hàm thuần; câu chữ ở messages "narr", kiểm ở tests/narrative.spec.ts). */

export type Category = "heavy" | "likelyMod" | "likely" | "chance" | "slight" | "dry";

/** Nhãn ngắn kiểu NWS, cùng ngưỡng với biểu tượng (story.forecastState) ở hai mức trên cùng. */
export function category(p1: number, p10: number | null, p25: number | null): Category {
  if ((p25 ?? 0) >= 0.25) return "heavy";
  if ((p10 ?? 0) >= 0.4) return "likelyMod";
  if (p1 >= 0.6) return "likely";
  if (p1 >= 0.35) return "chance";
  if (p1 >= 0.15) return "slight";
  return "dry";
}

/** Xác suất bằng lời thường: 0 ít khả năng · 1 có thể · 2 khá chắc · 3 gần như chắc chắn (cùng ngưỡng với build_blog_posts.chance_word). */
export function chanceWord(p: number): 0 | 1 | 2 | 3 {
  return p < 0.2 ? 0 : p < 0.4 ? 1 : p < 0.7 ? 2 : 3;
}

/** So xác suất với khí hậu của ngày đó: cao hơn / gần / thấp hơn mức thường gặp. */
export function vsClim(p: number, clim: number | null | undefined): "above" | "near" | "below" | null {
  if (clim == null || !(clim > 0)) return null;
  const r = p / clim;
  return r >= 1.25 ? "above" : r <= 0.75 ? "below" : "near";
}

export type DayNarr = { cat: Category; p1: number; p10: number | null; p25: number | null; mm: number;
  clim: number | null; vs: ReturnType<typeof vsClim>; low: boolean };

export function narrateDay(f: { p_ge_1: number; p_ge_10: number | null; p_ge_25: number | null; pred_mm: number;
  p_clim?: number | null; confidence?: string }): DayNarr {
  return { cat: category(f.p_ge_1, f.p_ge_10, f.p_ge_25), p1: f.p_ge_1, p10: f.p_ge_10, p25: f.p_ge_25, mm: f.pred_mm,
    clim: f.p_clim ?? null, vs: vsClim(f.p_ge_1, f.p_clim), low: f.confidence === "low" };
}

export type Episode = { start: string; end: string; mm: number; slots: number };

/** Đợt mưa trong chuỗi 5 phút (mốc = cuối khoảng): các mốc có mưa > 0, cho phép ngắt tối đa `gapMin` phút. */
export function episodes(rows: { t: string; mm: number | null }[], gapMin = 30): Episode[] {
  const out: Episode[] = [];
  let cur: Episode | null = null;
  for (const r of rows) {
    if (!(r.mm && r.mm > 0)) continue;
    const t = new Date(r.t).getTime();
    if (cur && t - new Date(cur.end).getTime() <= gapMin * 60_000) {
      cur.end = r.t; cur.mm += r.mm; cur.slots++;
    } else {
      cur = { start: new Date(t - 5 * 60_000).toISOString(), end: r.t, mm: r.mm, slots: 1 };
      out.push(cur);
    }
  }
  return out;
}

/** Câu tóm tắt hôm nay: đang mưa (đợt cuối kết thúc ≤ 15 phút trước mốc mới nhất), đã tạnh, hoặc khô. */
export function todayStatus(rows: { t: string; mm: number | null }[]) {
  const eps = episodes(rows);
  const total = rows.reduce((a, r) => a + (r.mm ?? 0), 0);
  if (!rows.length) return { kind: "nodata" as const, total, eps };
  const lastT = new Date(rows[rows.length - 1].t).getTime();
  const last = eps[eps.length - 1];
  if (!last) return { kind: "dry" as const, total, eps };
  if (lastT - new Date(last.end).getTime() <= 15 * 60_000) return { kind: "raining" as const, total, eps, ep: last };
  return { kind: "stopped" as const, total, eps, ep: last };
}
