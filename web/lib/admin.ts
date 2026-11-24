/** Logic thuần cho trang nội bộ (có test): khung "Cần chú ý" / "Đang ổn", nhóm chu kỳ theo ngày. */

export type Level = "critical" | "serious" | "warning";
export type Item = { level: Level | "good"; key: string; params?: Record<string, string | number>; href?: string };
export type Cycle = { kind: string; started: string; seconds: number | null; status: string };

export const LIMITS = { obsLagMin: 30, alertWriterMin: 5, cycleMin: 45, syncMin: 45, parityDays: 3, silentMin: 60, covWarn: 0.8, cycleSlowS: 600 };

const ageMin = (d: string | null | undefined, now: number) => (d ? (now - new Date(d).getTime()) / 60000 : null);
const daysBetween = (a: string, b: string) => Math.round((new Date(b).getTime() - new Date(a).getTime()) / 86400000);

export type HealthInput = {
  now: number;
  cycles: Cycle[];                                 // 7 ngày, mới nhất trước
  fresh: Record<string, string | null>;            // web.ops_freshness
  lastSync: string | null;
  parityIssue: string | null; latestIssue: string | null; // ngày phát hành gần nhất của CURRENT theo selection
  silent: number; nStations: number;               // trạm không có số đo ≥ silentMin phút
  qcFlags: number; qcStations: number;
  lowCoverage: number;                             // trạm có tỷ lệ nhãn hợp lệ < covWarn
};

/** Danh sách cần chú ý (nặng trước) và danh sách đang ổn. Mỗi mục là khóa i18n `admin.att.<key>` + tham số. */
export function attention(h: HealthInput): { bad: Item[]; good: Item[] } {
  const bad: Item[] = [], good: Item[] = [];
  const cyc = h.cycles.filter((c) => c.kind === "cycle");
  const lastOk = cyc.find((c) => c.status === "ok");
  const okAge = ageMin(lastOk?.started, h.now);
  const fails24 = cyc.filter((c) => c.status !== "ok" && h.now - new Date(c.started).getTime() < 86400000).length;
  if (okAge == null || okAge > LIMITS.cycleMin) bad.push({ level: "critical", key: "cycleStale", params: { min: okAge == null ? "—" : Math.round(okAge) }, href: "/admin/ops" });
  else good.push({ level: "good", key: "cycleOk", params: { min: Math.round(okAge) } });
  if (fails24 > 0) bad.push({ level: "serious", key: "cycleFails", params: { n: fails24 }, href: "/admin/ops" });

  const obsAge = ageMin(h.fresh.obs_latest_event, h.now);
  if (obsAge == null || obsAge > LIMITS.obsLagMin) bad.push({ level: "critical", key: "obsLag", params: { min: obsAge == null ? "—" : Math.round(obsAge) }, href: "/admin/ops" });
  else good.push({ level: "good", key: "obsOk", params: { min: Math.round(obsAge) } });
  const wAge = ageMin(h.fresh.obs_latest_updated, h.now);
  if (wAge != null && wAge > LIMITS.alertWriterMin) bad.push({ level: "serious", key: "alertWriter", params: { min: Math.round(wAge) }, href: "/admin/ops" });

  const sAge = ageMin(h.lastSync, h.now);
  if (sAge == null || sAge > LIMITS.syncMin) bad.push({ level: "serious", key: "syncStale", params: { min: sAge == null ? "—" : Math.round(sAge) }, href: "/admin/ops" });
  else good.push({ level: "good", key: "syncOk", params: { min: Math.round(sAge) } });

  if (h.latestIssue && h.parityIssue) {
    const gap = daysBetween(h.parityIssue, h.latestIssue);
    if (gap >= LIMITS.parityDays) bad.push({ level: "warning", key: "parityStuck", params: { day: h.parityIssue, n: gap }, href: "/admin/models" });
    else good.push({ level: "good", key: "parityOk" });
  }
  if (h.silent > 0) bad.push({ level: h.silent >= h.nStations * 0.2 ? "serious" : "warning", key: "silent", params: { n: h.silent, total: h.nStations }, href: "/admin/ops" });
  else good.push({ level: "good", key: "allReporting", params: { n: h.nStations } });
  if (h.qcFlags > 0) bad.push({ level: "warning", key: "qc", params: { n: h.qcFlags, st: h.qcStations }, href: "/admin/ops" });
  if (h.lowCoverage > 0) bad.push({ level: "warning", key: "coverage", params: { n: h.lowCoverage }, href: "/admin/data" });
  else good.push({ level: "good", key: "coverageOk" });

  const rank = { critical: 0, serious: 1, warning: 2 } as const;
  bad.sort((a, b) => rank[a.level as Level] - rank[b.level as Level]);
  return { bad, good };
}

/** Theo ngày SGT (cũ → mới): số chu kỳ, tỷ lệ ok, giây trung bình. */
export function cyclesByDay(cycles: Cycle[]) {
  const m = new Map<string, { n: number; ok: number; sec: number }>();
  for (const c of cycles) {
    if (c.kind !== "cycle") continue;
    const d = new Date(new Date(c.started).getTime() + 8 * 3600000).toISOString().slice(0, 10);
    const v = m.get(d) ?? { n: 0, ok: 0, sec: 0 };
    v.n++; if (c.status === "ok") v.ok++; v.sec += c.seconds ?? 0;
    m.set(d, v);
  }
  return [...m.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([day, v]) => ({ day, n: v.n, okFrac: v.ok / v.n, avgSec: v.sec / v.n }));
}
