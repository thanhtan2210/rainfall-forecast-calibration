import { expect, test } from "@playwright/test";
import { attention, cyclesByDay } from "../lib/admin";

const now = Date.parse("2026-11-24T10:00:00Z");
const ago = (min: number) => new Date(now - min * 60000).toISOString();
const base = {
  now, cycles: [{ kind: "cycle", started: ago(10), seconds: 300, status: "ok" }],
  fresh: { obs_latest_event: ago(6), obs_latest_updated: ago(1) }, lastSync: ago(12),
  parityIssue: "2026-11-23", latestIssue: "2026-11-24", silent: 0, nStations: 88, qcFlags: 0, qcStations: 0, lowCoverage: 0,
};

test("mọi thứ ổn → không có mục cần chú ý", () => {
  const r = attention(base);
  expect(r.bad).toEqual([]);
  expect(r.good.map((g) => g.key)).toEqual(["cycleOk", "obsOk", "syncOk", "parityOk", "allReporting", "coverageOk"]);
});

test("lỗi được xếp theo mức độ, parity đứng tính theo số ngày", () => {
  const r = attention({ ...base, cycles: [{ kind: "cycle", started: ago(90), seconds: 1, status: "error" }],
    parityIssue: "2026-11-21", silent: 30, qcFlags: 4, qcStations: 2 });
  expect(r.bad.map((b) => [b.level, b.key])).toEqual([
    ["critical", "cycleStale"], ["serious", "cycleFails"], ["serious", "silent"], ["warning", "parityStuck"], ["warning", "qc"]]);
  expect(r.bad.find((b) => b.key === "parityStuck")!.params).toEqual({ day: "2026-11-21", n: 3 });
});

test("cyclesByDay nhóm theo ngày SGT", () => {
  const r = cyclesByDay([
    { kind: "cycle", started: "2026-11-23T15:30:00Z", seconds: 200, status: "ok" },   // 23:30 SGT ngày 23
    { kind: "cycle", started: "2026-11-23T16:30:00Z", seconds: 400, status: "error" }, // 00:30 SGT ngày 24
    { kind: "cycle", started: "2026-11-23T17:30:00Z", seconds: 600, status: "ok" },
    { kind: "history", started: "2026-11-23T17:30:00Z", seconds: 9, status: "ok" },
  ]);
  expect(r).toEqual([{ day: "2026-11-23", n: 1, okFrac: 1, avgSec: 200 }, { day: "2026-11-24", n: 2, okFrac: 0.5, avgSec: 500 }]);
});
