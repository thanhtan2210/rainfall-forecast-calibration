/** Phép tính kể chuyện (lib/story.ts) trên dữ liệu tổng hợp — không cần Postgres. */
import { expect, test } from "@playwright/test";
import { heroState, monthToDate, nearestRegion, regionsRaining, yearRecords } from "@/lib/story";

const days = (start: string, mms: number[]) => mms.map((mm, i) => {
  const d = new Date(start + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + i);
  return { day: d.toISOString().slice(0, 10), mm };
});

test("vùng gần nhất và vùng đang mưa", () => {
  expect(nearestRegion(1.36, 103.95)).toBe("east");
  expect(nearestRegion(1.43, 103.82)).toBe("north");
  const r = regionsRaining([
    { lat: 1.36, lon: 103.95, rain_1h: 2 }, { lat: 1.35, lon: 103.93, rain_1h: 0 },      // đông 50 %
    { lat: 1.36, lon: 103.70, rain_1h: 0 }, { lat: 1.35, lon: 103.71, rain_1h: 0 },      // tây 0 %
    { lat: 1.36, lon: 103.70, rain_1h: 5, stale: true },                                // im lặng: bỏ
  ]);
  expect(r.map((x) => x.region)).toEqual(["east"]);
});

test("trạng thái", () => {
  expect(heroState(0.1, 1)).toBe("storm");
  expect(heroState(0.5, 0)).toBe("rain");
  expect(heroState(0.05, 0)).toBe("showers");
  expect(heroState(0, 0)).toBe("dry");
});

test("tháng này so với cùng kỳ: chỉ tính ngày 1 → ngày cuối, bỏ năm thiếu ngày", () => {
  const d = [...days("2024-11-01", Array(30).fill(2)), ...days("2025-11-01", Array(30).fill(4)),
    ...days("2026-10-31", [99]), ...days("2026-11-01", Array(10).fill(3)), ...days("2023-11-01", [50, 50])];
  const m = monthToDate(d)!;
  expect([m.year, m.month, m.lastDay]).toEqual([2026, 11, "2026-11-10"]);
  expect(m.sum).toBe(30);
  expect(m.avg).toBe(30);           // (2 × 10 + 4 × 10) / 2; 2023 thiếu ngày → bỏ
  expect(m.nYears).toBe(2);
  expect(m.rankWetter).toBe(1);     // 2025 (40 mm) ẩm hơn
});

test("con số trong năm: ngày mưa nhất, đợt khô dài nhất và đang diễn ra", () => {
  const r = yearRecords(days("2026-01-01", [5, 0, 0, 0, 20, 0.5, 2, 0, 0]))!;
  expect(r.wettest.mm).toBe(20);
  expect(r.wetDays).toBe(3);
  expect(r.longestDry).toBe(3);
  expect(r.longestDryEnd).toBe("2026-01-04");
  expect(r.currentDry).toBe(2);
});
