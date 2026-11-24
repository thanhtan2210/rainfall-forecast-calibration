import { getTranslations, setRequestLocale } from "next-intl/server";
import { Kpi, Panel, StatusRow } from "@/components/admin/ui";
import { Link } from "@/i18n/navigation";
import { attention, cyclesByDay, LIMITS } from "@/lib/admin";
import { fmtNum, fmtPct } from "@/lib/format";
import { adminHealth, labelCoverage, opsCycles, opsFreshness, qcRecent, registry, skillTimeline } from "@/lib/queries";

/** Tổng quan nội bộ: 4 ô chỉ số, "Cần chú ý" / "Đang ổn", kỹ năng CURRENT so với SHADOW theo hạn. */
export default async function AdminOverview({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("admin");
  const [cycles, fresh, health, qc, cov, reg, skill] = await Promise.all([
    opsCycles(), opsFreshness(), adminHealth(), qcRecent(), labelCoverage(), registry(), skillTimeline()]);
  const now = Date.now();
  const { bad, good } = attention({
    now, cycles, fresh, lastSync: health.last_sync, parityIssue: health.parity_issue, latestIssue: health.latest_issue,
    silent: health.silent, nStations: health.n_stations, qcFlags: qc.reduce((a, q) => a + Number(q.n), 0),
    qcStations: new Set(qc.map((q) => q.station_id)).size, lowCoverage: cov.filter((c) => c.valid / c.n < LIMITS.covWarn).length,
  });

  const days = cyclesByDay(cycles);
  const cyc = cycles.filter((c) => c.kind === "cycle");
  const okFrac = cyc.length ? cyc.filter((c) => c.status === "ok").length / cyc.length : null;
  const avgSec = cyc.length ? cyc.reduce((a, c) => a + (c.seconds ?? 0), 0) / cyc.length : null;
  const today = days.at(-1), prev = days.at(-2);
  const lag = fresh.obs_latest_event ? (now - new Date(fresh.obs_latest_event).getTime()) / 60000 : null;

  const cur = reg.find((r) => r.role === "current")?.model_version;
  const sha = reg.find((r) => r.role === "shadow")?.model_version;
  const series = (src: string | undefined, lead: number) => skill.filter((s) => s.source === `${src}_latest` && s.lead_d === lead);
  const s1 = series(cur, 1);
  const bssNow = s1.at(-1)?.bss ?? null, bssWeek = s1.at(-8)?.bss ?? null;
  const leads = [1, 2, 3, 4, 5, 6, 7].map((l) => ({ l, c: series(cur, l).at(-1)?.bss ?? null, s: series(sha, l).at(-1)?.bss ?? null }));
  const sign = (x: number) => (x > 0 ? "+" : "");

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">{t("overview")}</h1>
        <p className="text-sm text-ink-2">{t("overviewSub")}</p>
      </div>

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi label={t("kpi.okRate")} value={okFrac == null ? "—" : fmtPct(okFrac, locale)} href="/admin/ops"
          tone={okFrac != null && okFrac < 0.9 ? "critical" : undefined}
          sub={t("kpi.okRateSub", { n: cyc.length })} spark={days.map((d) => d.okFrac)} />
        <Kpi label={t("kpi.cycleTime")} value={avgSec == null ? "—" : `${fmtNum(avgSec / 60, locale, 1)}′`} href="/admin/ops"
          goodUp={false} delta={today && prev ? today.avgSec - prev.avgSec : null}
          deltaText={today && prev ? t("kpi.vsYesterday", { v: `${sign(today.avgSec - prev.avgSec)}${fmtNum((today.avgSec - prev.avgSec) / 60, locale, 1)}′` }) : undefined}
          spark={days.map((d) => d.avgSec)} />
        <Kpi label={t("kpi.lag")} value={lag == null ? "—" : `${fmtNum(lag, locale, 0)}′`} href="/admin/ops"
          tone={lag == null || lag > LIMITS.obsLagMin ? "critical" : undefined}
          sub={t("kpi.lagSub", { n: health.n_stations - health.silent, total: health.n_stations })} />
        <Kpi label={t("kpi.bss")} value={bssNow == null ? "—" : fmtNum(bssNow, locale, 3)} href="/admin/models"
          delta={bssNow != null && bssWeek != null ? bssNow - bssWeek : null}
          deltaText={bssNow != null && bssWeek != null ? t("kpi.vsWeek", { v: `${sign(bssNow - bssWeek)}${fmtNum(bssNow - bssWeek, locale, 3)}` }) : undefined}
          sub={t("kpi.bssSub")} spark={s1.map((s) => s.bss)} />
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title={<>{t("attention")} {bad.length > 0 && <span className="ml-1 rounded-full px-2 py-0.5 text-xs text-white" style={{ background: "var(--status-critical)" }}>{bad.length}</span>}</>}>
          {bad.length === 0 ? <p className="text-ink-2">{t("allClear")}</p> : (
            <ul className="-my-2.5 divide-y divide-line">
              {bad.map((b) => <StatusRow key={b.key} level={b.level} title={t(`att.${b.key}`, b.params)} hint={t(`hint.${b.key}`)} href={b.href} />)}
            </ul>
          )}
        </Panel>
        <Panel title={t("working")}>
          <ul className="-my-2.5 divide-y divide-line">
            {good.map((g) => <StatusRow key={g.key} level="good" title={t(`att.${g.key}`, g.params)} />)}
          </ul>
        </Panel>
      </div>

      <Panel title={t("leadTable")} action={<Link href="/admin/models" className="text-accent hover:underline">{t("models")} →</Link>}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-2">
              <tr><th className="py-1 font-normal">{t("lead")}</th><th className="text-right font-normal">CURRENT</th><th className="text-right font-normal">SHADOW</th><th className="text-right font-normal">{t("diff")}</th></tr>
            </thead>
            <tbody>
              {leads.map(({ l, c, s }) => {
                const d = c != null && s != null ? c - s : null;
                return (
                  <tr key={l} className="border-t border-line">
                    <td className="py-1.5">+{l}</td>
                    <td className="text-right font-medium">{fmtNum(c, locale, 3)}</td>
                    <td className="text-right text-ink-2">{fmtNum(s, locale, 3)}</td>
                    <td className="text-right font-medium" style={{ color: d == null || Math.abs(d) < 0.005 ? "var(--ink-2)" : d > 0 ? "var(--status-good)" : "var(--status-critical)" }}>
                      {d == null ? "—" : `${d > 0.005 ? "▲" : d < -0.005 ? "▼" : "•"} ${sign(d)}${fmtNum(d, locale, 3)}`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-muted">{t("leadNote")}</p>
      </Panel>
    </div>
  );
}
