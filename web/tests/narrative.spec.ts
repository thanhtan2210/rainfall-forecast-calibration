/** Dự báo bằng lời và dòng thời gian mưa (lib/narrative.ts) trên dữ liệu tổng hợp — không cần Postgres. */
import { expect, test } from "@playwright/test";
import { category, chanceWord, episodes, narrateDay, todayStatus, vsClim } from "@/lib/narrative";

test("nhãn theo ngưỡng", () => {
  expect(category(0.05, 0, 0)).toBe("dry");
  expect(category(0.2, 0.02, 0)).toBe("slight");
  expect(category(0.4, 0.1, 0.02)).toBe("chance");
  expect(category(0.7, 0.2, 0.05)).toBe("likely");
  expect(category(0.7, 0.45, 0.1)).toBe("likelyMod");
  expect(category(0.8, 0.5, 0.3)).toBe("heavy");
  expect(category(0.4, null, null)).toBe("chance");
});

test("so với khí hậu", () => {
  expect(vsClim(0.6, 0.4)).toBe("above");
  expect(vsClim(0.42, 0.4)).toBe("near");
  expect(vsClim(0.2, 0.4)).toBe("below");
  expect(vsClim(0.2, null)).toBeNull();
  expect(narrateDay({ p_ge_1: 0.6, p_ge_10: 0.1, p_ge_25: null, pred_mm: 4, p_clim: 0.4, confidence: "low" }))
    .toMatchObject({ cat: "likely", vs: "above", low: true });
});

const slot = (h: number, m: number, mm: number) => ({ t: new Date(Date.UTC(2026, 10, 27, h, m)).toISOString(), mm });

test("đợt mưa gộp chỗ ngắt ≤ 30 phút", () => {
  const rows = [slot(6, 0, 0), slot(6, 5, 1), slot(6, 10, 2), slot(6, 35, 0.5), slot(7, 30, 3), slot(7, 35, 0)];
  const e = episodes(rows);
  expect(e).toHaveLength(2);
  expect(e[0]).toMatchObject({ start: slot(6, 0, 0).t, end: slot(6, 35, 0).t, mm: 3.5, slots: 3 });
  expect(e[1].mm).toBe(3);
});

test("trạng thái hôm nay", () => {
  expect(todayStatus([]).kind).toBe("nodata");
  expect(todayStatus([slot(1, 0, 0), slot(1, 5, 0)]).kind).toBe("dry");
  const raining = todayStatus([slot(1, 0, 1), slot(1, 5, 2), slot(1, 10, 0)]);
  expect(raining.kind).toBe("raining");
  expect(raining.total).toBe(3);
  expect(todayStatus([slot(1, 0, 1), slot(1, 5, 0), slot(1, 10, 0), slot(1, 15, 0), slot(1, 20, 0)]).kind).toBe("stopped");
});

test("xác suất bằng lời (cùng ngưỡng với Python chance_word)", () => {
  expect([0.1, 0.2, 0.39, 0.4, 0.69, 0.7].map(chanceWord)).toEqual([0, 1, 1, 2, 2, 3]);
});
