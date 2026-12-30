import { getTranslations, setRequestLocale } from "next-intl/server";
import { fmtDay, fmtPct } from "@/lib/format";
import { vnModel, vnSkill, type VnScore } from "@/lib/queries_vn";

export const revalidate = 3600;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "vn.acc" }))("title") };
}

const MMS = [1, 5, 10] as const;
const LEADS = [1, 2, 3] as const;
const REGIONS = ["bac", "trung", "nam"] as const;
const TARGET = 0.9;

/** Chấm điểm Việt Nam: kiểm tra cuối một lần (holdout.json), kiểm tra chéo lúc train (meta.json), và chấm trực tiếp
 *  trên dự báo đã phát (serving_vn.score). Luôn báo độ chính xác khi có kết luận kèm độ phủ. */
export default async function VnAccuracy({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("vn");
  const ta = await getTranslations("vn.acc");
  const [m, live] = await Promise.all([vnModel().catch(() => null), vnSkill(3650).catch(() => [])]);
  const p = (x: number | null | undefined) => fmtPct(x, locale);
  const hit = (x: number | null | undefined) => (x != null && x >= TARGET ? "font-semibold text-ink" : "");
  const ci = (s: VnScore) => (s.ci ? `${p(s.ci[0])}–${p(s.ci[1])}` : "—");
  const res = m?.holdout?.results ?? {};
  const cell = (mm: number, l: number) => res[`${mm}mm_lead${l}`];
  const dmy = (d: string) => fmtDay(d, locale, { day: "numeric", month: "numeric", year: "numeric" });
  const months = Object.keys(cell(1, 1)?.month ?? {}).sort((a, b) => Number(a) - Number(b));

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">{ta("title")}</h1>
        <p className="text-ink-2">{ta("subtitle")}</p>
        {m && (
          <p className="text-xs text-ink-2">
            {m.version} · {ta("trainEnd", { day: dmy(m.meta.train_end) })} · {ta("holdoutFrom", { day: dmy(m.meta.holdout_start) })}
            {m.holdout && ` · ${ta("rows", { n: m.holdout.rows.toLocaleString(locale) })}`}
          </p>
        )}
      </div>

      {!m?.holdout ? <p>{ta("noModel")}</p> : (
        <>
          <section className="card overflow-x-auto p-4">
            <h2 className="font-medium">{ta("holdoutTitle")}</h2>
            <p className="text-sm text-ink-2">{ta("holdoutNote")}</p>
            <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
              <thead className="text-left text-muted">
                <tr><th className="font-normal">{t("threshold")}</th><th className="font-normal">{t("lead")}</th>
                  <th className="font-normal">{t("accBase")}</th><th className="font-normal">{t("accRaw")}</th>
                  <th className="font-normal">LR</th><th className="font-normal">GB</th>
                  <th className="font-normal">{ta("blend")}</th><th className="font-normal">{ta("ci")}</th>
                  <th className="font-normal">{t("accDecided")}</th><th className="font-normal">{t("coverage")}</th>
                  <th className="font-normal">{ta("recall")}</th></tr>
              </thead>
              <tbody>
                {MMS.flatMap((mm) => LEADS.map((l) => {
                  const c = cell(mm, l);
                  if (!c) return null;
                  return (
                    <tr key={`${mm}-${l}`} className="border-t border-line">
                      <td className="py-1">{l === 1 ? `≥ ${mm} mm` : ""}</td><td>{t("leadN", { n: l })}</td>
                      <td>{p(c.base)}</td><td>{p(c.raw)}</td><td>{p(c.lr)}</td><td>{p(c.gb)}</td>
                      <td className={hit(c.blend.acc)}>{p(c.blend.acc)}</td>
                      <td className="text-ink-2">{ci(c.blend)}</td>
                      <td className={hit(c.blend.concl_acc)}>{p(c.blend.concl_acc)}</td><td>{p(c.blend.coverage)}</td>
                      <td>{p(c.blend.recall)}</td>
                    </tr>
                  );
                }))}
              </tbody>
            </table>
            <p className="mt-1 text-xs text-muted">{ta("legend")}</p>
          </section>

          <section className="grid gap-4 lg:grid-cols-2">
            <div className="card overflow-x-auto p-4">
              <h2 className="font-medium">{ta("regionTitle")}</h2>
              <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
                <thead className="text-left text-muted">
                  <tr><th className="font-normal">{t("threshold")}</th><th className="font-normal">{t("regionCol")}</th>
                    <th className="font-normal">{t("accAll")}</th><th className="font-normal">{t("accDecided")}</th>
                    <th className="font-normal">{t("coverage")}</th></tr>
                </thead>
                <tbody>
                  {MMS.flatMap((mm) => REGIONS.map((g) => {
                    const r = cell(mm, 1)?.region?.[g];
                    if (!r) return null;
                    return (
                      <tr key={`${mm}-${g}`} className="border-t border-line">
                        <td className="py-1">{g === "bac" ? `≥ ${mm} mm` : ""}</td><td>{t(`region.${g}`)}</td>
                        <td>{p(r.acc)}</td><td className={hit(r.concl_acc)}>{p(r.concl_acc)}</td><td>{p(r.coverage)}</td>
                      </tr>
                    );
                  }))}
                </tbody>
              </table>
              <p className="mt-1 text-xs text-muted">{ta("lead1Only")}</p>
            </div>
            <div className="card overflow-x-auto p-4">
              <h2 className="font-medium">{ta("monthTitle")}</h2>
              <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
                <thead className="text-left text-muted">
                  <tr><th className="font-normal">{ta("month")}</th><th className="font-normal">{t("nCol")}</th>
                    <th className="font-normal">{t("accAll")}</th><th className="font-normal">{t("accDecided")}</th>
                    <th className="font-normal">{t("coverage")}</th></tr>
                </thead>
                <tbody>
                  {months.map((mo) => {
                    const r = cell(1, 1)!.month![mo];
                    return (
                      <tr key={mo} className="border-t border-line">
                        <td className="py-1">{ta("monthN", { n: mo })}</td><td>{r.n}</td><td>{p(r.acc)}</td>
                        <td className={hit(r.concl_acc)}>{p(r.concl_acc)}</td><td>{p(r.coverage)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p className="mt-1 text-xs text-muted">{ta("month1mm")}</p>
            </div>
          </section>

          <section className="card overflow-x-auto p-4">
            <h2 className="font-medium">{ta("cvTitle")}</h2>
            <p className="text-sm text-ink-2">{ta("cvNote")}</p>
            <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
              <thead className="text-left text-muted">
                <tr><th className="font-normal">{t("threshold")}</th><th className="font-normal">{t("accBase")}</th>
                  <th className="font-normal">{t("accAll")}</th><th className="font-normal">{t("accDecided")}</th>
                  <th className="font-normal">{t("coverage")}</th>
                  {REGIONS.map((g) => <th key={g} className="font-normal">{ta("cut", { region: t(`region.${g}`) })}</th>)}</tr>
              </thead>
              <tbody>
                {MMS.map((mm) => {
                  const c = m.meta.cv[String(mm)];
                  if (!c) return null;
                  return (
                    <tr key={mm} className="border-t border-line">
                      <td className="py-1">≥ {mm} mm</td><td>{p(c.base)}</td><td>{p(c.acc)}</td>
                      <td className={hit(c.concl_acc)}>{p(c.concl_acc)}</td><td>{p(c.coverage)}</td>
                      {REGIONS.map((g) => <td key={g}>{p(m.meta.conclusion_cut[String(mm)]?.[g])}</td>)}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>
        </>
      )}

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{ta("liveTitle")}</h2>
        <p className="text-sm text-ink-2">{ta("liveNote")}</p>
        {!live.length ? <p className="mt-2 text-sm">{t("noScore")}</p> : (
          <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
            <thead className="text-left text-muted">
              <tr><th className="font-normal">{t("threshold")}</th><th className="font-normal">{t("lead")}</th>
                <th className="font-normal">{t("nCol")}</th><th className="font-normal">{t("accAll")}</th>
                <th className="font-normal">{t("accDecided")}</th><th className="font-normal">{t("coverage")}</th>
                <th className="font-normal">{t("accRaw")}</th><th className="font-normal">{t("accBase")}</th></tr>
            </thead>
            <tbody>
              {live.map((s) => (
                <tr key={`${s.threshold_mm}-${s.lead_d}`} className="border-t border-line">
                  <td className="py-1">≥ {s.threshold_mm} mm</td><td>{t("leadN", { n: s.lead_d })}</td><td>{s.n}</td>
                  <td className={hit(s.acc)}>{p(s.acc)}</td><td className={hit(s.decided_acc)}>{p(s.decided_acc)}</td>
                  <td>{p(s.coverage)}</td><td>{p(s.raw_acc)}</td><td>{p(s.base)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
