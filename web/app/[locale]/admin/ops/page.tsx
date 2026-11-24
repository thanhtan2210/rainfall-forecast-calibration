import { getTranslations, setRequestLocale } from "next-intl/server";
import { fmtNum, fmtTime } from "@/lib/format";
import { opsCycles, opsFreshness, qcRecent, syncState } from "@/lib/queries";

const ageMin = (d: string | null) => (d ? Math.round((Date.now() - new Date(d).getTime()) / 60000) : null);

export default async function OpsPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("admin");
  const [cycles, fresh, qc, sync] = await Promise.all([opsCycles(), opsFreshness(), qcRecent(), syncState()]);
  const fmt = (d: string | null) => (d ? fmtTime(d, locale, { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "—");
  const cyc = cycles.filter((c) => c.kind === "cycle");
  const bad = cycles.filter((c) => c.status !== "ok");
  // ngưỡng cảnh báo độ trễ (phút): quá thì tô màu trạng thái serious, kèm chữ
  const LIMIT: Record<string, number> = { obs_latest_event: 30, obs_latest_updated: 5, last_ok_cycle: 45, last_sync: 45 };
  return (
    <div className="space-y-6">
      <section className="card p-4">
        <h2 className="mb-2 font-medium">{t("freshness")}</h2>
        <table className="text-sm">
          <tbody>
            {Object.entries(fresh).map(([k, v]) => {
              const a = typeof v === "string" && v.length > 10 ? ageMin(v) : null;
              const late = a != null && LIMIT[k] != null && a > LIMIT[k];
              return (
                <tr key={k} className="border-t border-line first:border-0">
                  <td className="py-1 pr-6 font-mono text-xs">{k}</td>
                  <td className="pr-6">{v && v.length > 10 ? fmt(v) : v ?? "—"}</td>
                  <td style={{ color: late ? "var(--status-serious)" : "var(--ink-2)" }}>
                    {a != null ? `${t("lag")} ${a}′${late ? " ⚠" : ""}` : ""}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("cycles")}</h2>
        <p className="text-sm text-ink-2">
          {cyc.length} · ok {cyc.filter((c) => c.status === "ok").length} · {t("seconds")} TB{" "}
          {fmtNum(cyc.reduce((a, c) => a + (c.seconds ?? 0), 0) / Math.max(1, cyc.length), locale, 0)}
        </p>
        {bad.length > 0 && (
          <table className="mt-2 w-full text-sm">
            <thead className="text-left text-ink-2"><tr><th>{t("started")}</th><th>{t("kind")}</th><th>{t("error")}</th></tr></thead>
            <tbody>
              {bad.slice(0, 20).map((c) => (
                <tr key={c.kind + c.started} className="border-t border-line">
                  <td className="py-1 whitespace-nowrap pr-4">{fmt(c.started)}</td>
                  <td className="pr-4" style={{ color: "var(--status-critical)" }}>✕ {c.kind}</td>
                  <td className="font-mono text-xs">{JSON.stringify(c.detail).slice(0, 220)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <table className="mt-3 w-full text-sm">
          <thead className="text-left text-ink-2"><tr><th>{t("started")}</th><th>{t("kind")}</th><th>{t("status")}</th><th className="text-right">{t("seconds")}</th></tr></thead>
          <tbody>
            {cycles.slice(0, 30).map((c) => (
              <tr key={c.kind + c.started} className="border-t border-line">
                <td className="py-0.5 whitespace-nowrap">{fmt(c.started)}</td><td>{c.kind}</td>
                <td style={{ color: c.status === "ok" ? "var(--ink-2)" : "var(--status-critical)" }}>{c.status === "ok" ? "✓ ok" : `✕ ${c.status}`}</td>
                <td className="text-right">{fmtNum(c.seconds, locale, 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="card p-4">
          <h2 className="mb-2 font-medium">{t("qc")}</h2>
          <table className="w-full text-sm">
            <tbody>
              {qc.map((q) => (
                <tr key={q.station_id + q.check} className="border-t border-line first:border-0">
                  <td className="py-0.5">{q.station_name ?? q.station_id}</td><td className="font-mono text-xs">{q.check}</td>
                  <td className="text-right">{q.n}</td><td className="pl-3 text-xs text-muted">{fmt(q.last)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="card p-4">
          <h2 className="mb-2 font-medium">sync_state</h2>
          <table className="w-full text-sm">
            <tbody>
              {sync.map((s) => (
                <tr key={s.table_name} className="border-t border-line first:border-0">
                  <td className="py-0.5 font-mono text-xs">{s.table_name}</td><td className="text-right">v{s.delta_version}</td>
                  <td className="text-right">{fmtNum(s.n_rows, locale, 0)}</td><td className="pl-3 text-xs text-muted">{fmt(s.synced_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
