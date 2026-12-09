import { getTranslations, setRequestLocale } from "next-intl/server";
import { BarList, Panel, StatusRow } from "@/components/admin/ui";
import { cyclesByDay } from "@/lib/admin";
import { fmtNum, fmtPct, fmtTime } from "@/lib/format";
import { opsCycles, opsFreshness, qcRecent, syncState } from "@/lib/queries";

const ageMin = (d: string | null) => (d ? Math.round((Date.now() - new Date(d).getTime()) / 60000) : null);
// ngưỡng độ trễ (phút): quá thì tô màu trạng thái, kèm ký hiệu
const LIMIT: Record<string, number> = { obs_latest_event: 30, obs_latest_updated: 5, obs_5min_event: 45, last_ok_cycle: 45, last_sync: 45 };

/** Vận hành: độ tươi, thời gian từng chu kỳ 48 giờ (cột; lỗi tô đỏ), tỷ lệ ok theo ngày, lỗi gần đây, QC, sync_state. */
export default async function OpsPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("admin");
  const [cycles, fresh, qc, sync] = await Promise.all([opsCycles(), opsFreshness(), qcRecent(), syncState()]);
  const fmt = (d: string | null) => (d ? fmtTime(d, locale, { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "—");
  const bad = cycles.filter((c) => c.status !== "ok");
  const days = cyclesByDay(cycles);

  // cột thời gian chạy: chu kỳ 48 giờ qua, cũ → mới
  const since = Date.now() - 48 * 3600000;
  const recent = cycles.filter((c) => c.kind === "cycle" && new Date(c.started).getTime() >= since).reverse();
  const secs = recent.map((c) => c.seconds ?? 0).sort((a, b) => a - b);
  const median = secs[Math.floor(secs.length / 2)] ?? 0;
  const maxS = Math.min(Math.max(60, ...secs), Math.max(60, median * 4));
  const W = 900, H = 190, L = 36, B = 20, bw = (W - L) / Math.max(1, recent.length);
  const y = (s: number) => 16 + (H - 16 - B) * (1 - s / maxS);
  const ticks = [0, maxS / 2, maxS];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">{t("ops")}</h1>
        <p className="text-sm text-ink-2">{t("opsSub")}</p>
      </div>

      <div>

        <Panel title={t("cycles48")}>
          {recent.length === 0 ? <p className="text-ink-2">—</p> : (
            <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={t("cycles48")}>
              {ticks.map((s) => (
                <g key={s}>
                  <line x1={L} x2={W} y1={y(s)} y2={y(s)} stroke={s === 0 ? "var(--axis)" : "var(--grid)"} />
                  <text x={L - 6} y={y(s) + 4} fontSize={10} textAnchor="end" fill="var(--muted)">{fmtNum(s / 60, locale, 0)}′</text>
                </g>
              ))}
              {recent.map((c, i) => {
                const raw = c.seconds ?? 0, s = Math.min(raw, maxS), fail = c.status !== "ok";
                return (
                  <g key={c.started}>
                  {raw > maxS && <text x={L + i * bw + bw / 2} y={y(s) - 2} fontSize={9} textAnchor="middle" fill="var(--ink-2)">▲{fmtNum(raw / 60, locale, 0)}′</text>}
                  <rect x={L + i * bw + bw * 0.15} y={y(s) + (raw > maxS ? 10 : 0)} width={Math.max(1, bw * 0.7)} height={Math.max(1, y(0) - y(s) - (raw > maxS ? 10 : 0))} rx={Math.min(2, bw * 0.3)}
                    fill={fail ? "var(--status-critical)" : "var(--series-1)"}>
                    <title>{`${fmt(c.started)} · ${fmtNum(raw, locale, 0)} s · ${c.status}`}</title>
                  </rect>
                  </g>
                );
              })}
              {[0, Math.floor(recent.length / 2), recent.length - 1].map((i) => (
                <text key={i} x={L + i * bw + bw / 2} y={H - 4} fontSize={10} textAnchor="middle" fill="var(--muted)">{fmt(recent[i].started)}</text>
              ))}
            </svg>
          )}
          <p className="mt-2 text-xs text-muted">{t("cycles48Note")}</p>
        </Panel>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <Panel title={t("freshness")}>
          <ul className="-my-2.5 divide-y divide-line">
            {Object.entries(fresh).map(([k, v]) => {
              const isTime = typeof v === "string" && v.length > 10;
              const a = isTime ? ageMin(v) : null;
              const late = a != null && LIMIT[k] != null && a > LIMIT[k];
              return (
                <StatusRow key={k} level={late ? "serious" : "good"}
                  title={<span className="font-mono text-xs">{k}</span>}
                  hint={<>{isTime ? fmt(v) : v ?? "—"}{a != null && <> · {t("lag")} {a}′</>}</>} />
              );
            })}
          </ul>
        </Panel>
        <Panel title={t("okByDay")}>
          <BarList warnBelow={0.9} rows={days.map((d) => ({
            key: d.day, label: d.day.slice(5).split("-").reverse().join("/"), sub: `${d.n} · ${fmtNum(d.avgSec / 60, locale, 1)}′`,
            frac: d.okFrac, text: fmtPct(d.okFrac, locale) }))} />
        </Panel>
        <Panel title={<>{t("recentErrors")} {bad.length > 0 && <span className="ml-1 text-sm text-ink-2">({bad.length})</span>}</>}>
          {bad.length === 0 ? <p className="text-ink-2">{t("noErrors")}</p> : (
            <ul className="-my-2.5 divide-y divide-line">
              {bad.slice(0, 8).map((c) => (
                <StatusRow key={c.kind + c.started} level="critical" title={<>{fmt(c.started)} · {c.kind} · {c.status}</>}
                  hint={<span className="break-all font-mono text-xs">{JSON.stringify(c.detail).slice(0, 220)}</span>} />
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title={t("qc")}>
          {qc.length === 0 ? <p className="text-ink-2">—</p> : (
            <table className="w-full text-sm">
              <tbody>
                {qc.map((q) => (
                  <tr key={q.station_id + q.check} className="border-t border-line first:border-0">
                    <td className="py-1.5">{q.station_name ?? q.station_id}</td><td className="font-mono text-xs text-ink-2">{q.check}</td>
                    <td className="text-right font-medium">{q.n}</td><td className="pl-3 text-right text-xs text-muted">{fmt(q.last)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
        <Panel title="sync_state">
          <table className="w-full text-sm">
            <tbody>
              {sync.map((s) => (
                <tr key={s.table_name} className="border-t border-line first:border-0">
                  <td className="py-1.5 font-mono text-xs">{s.table_name}</td><td className="text-right text-ink-2">v{s.delta_version}</td>
                  <td className="text-right">{fmtNum(s.n_rows, locale, 0)}</td><td className="pl-3 text-right text-xs text-muted">{fmt(s.synced_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </div>
    </div>
  );
}
