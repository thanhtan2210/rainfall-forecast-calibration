import { getTranslations, setRequestLocale } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum } from "@/lib/format";
import { registry, reliability, skillSamePeriod } from "@/lib/queries";

export const revalidate = 900;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "accuracy" }))("title") };
}

/** source trong serving.score → khóa nhãn i18n; null = không hiển thị.
 *  Web hiển thị CURRENT áp lên selection latest → "current" = <CURRENT>_latest; bản cũ (SHADOW) so theo parity;
 *  nguồn thô theo parity (cùng dữ liệu mô hình được huấn luyện). */
function sourceKey(src: string, reg: { model_version: string; role: string }[]): string | null {
  const latest = src.endsWith("_latest");
  const base = src.replace(/_(parity|latest)$/, "");
  const r = reg.find((x) => x.model_version === base);
  if (r) return r.role === "current" ? (latest ? "current" : null) : latest ? null : "shadow";
  if (latest) return null;
  if (base === "raw-clim-shrink-v1") return "shrink";
  return base; // raw_<model>, nea_24h, nea_4d
}

const REL_SOURCES = [["current", "var(--series-1)"], ["nea_24h", "var(--series-2)"], ["raw_ecmwf_ifs025", "var(--series-3)"]] as const;
const SEASONS = ["all", "ne", "inter1", "sw", "inter2"] as const;

export default async function AccuracyPage({ params, searchParams }:
  { params: Promise<{ locale: string }>; searchParams: Promise<{ win?: string; season?: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const sp = await searchParams;
  const win = sp.win === "all" ? "all" : "90d";
  const season = (SEASONS as readonly string[]).includes(sp.season ?? "") ? sp.season! : "all";
  const t = await getTranslations("accuracy");
  const tc = await getTranslations("common");
  const [reg, rel, skill] = await Promise.all([registry(), reliability(win), skillSamePeriod()]);

  // reliability: hạn 1 ngày, mùa chọn (NULL = gộp mùa)
  const series = REL_SOURCES.map(([key, color]) => ({
    key, color,
    pts: rel.filter((r) => r.lead_d === 1 && sourceKey(r.source, reg) === key && (season === "all" ? r.season == null : r.season === season) && r.n >= 20)
      .sort((a, b) => a.bin - b.bin),
  })).filter((s) => s.pts.length);
  const nMax = Math.max(1, ...series.flatMap((s) => s.pts.map((p) => p.n)));
  const S = 300, P = 36, R = 14;
  const px = (v: number) => P + v * (S - P - R), py = (v: number) => S - P - v * (S - P - R);

  // bảng kỹ năng: nguồn × hạn (BSS toàn bộ)
  const keys = ["current", "shadow", "nea_24h", "nea_4d", "raw_ecmwf_ifs025", "raw_ecmwf_aifs025_single", "raw_gfs_seamless", "raw_gem_global", "raw_jma_seamless"];
  const curRow = skill.find((s) => sourceKey(s.source, reg) === "current");
  const leads = [1, 2, 3, 4, 5, 6, 7];
  const cell = (k: string, l: number) => skill.find((s) => sourceKey(s.source, reg) === k && s.lead_d === l);
  const pill = (on: boolean) => `rounded-md border px-2 py-1 ${on ? "border-accent font-medium" : "border-line text-ink-2"}`;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-ink-2">{t("intro")}</p>
      </div>

      <section className="card p-4">
        <h2 className="font-medium">{t("reliability")}</h2>
        <p className="text-sm text-ink-2">{t("reliabilityNote")}</p>
        <div className="mt-2 flex flex-wrap gap-2 text-sm">
          {(["90d", "all"] as const).map((w) => (
            <Link key={w} href={{ pathname: "/accuracy", query: { win: w, season } }} className={pill(w === win)}>
              {w === "90d" ? t("win90") : t("winAll")}
            </Link>
          ))}
          <span className="mx-1 text-line">|</span>
          {SEASONS.map((s) => (
            <Link key={s} href={{ pathname: "/accuracy", query: { win, season: s } }} className={pill(s === season)}>
              {tc(`season.${s}`)}
            </Link>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-start gap-6">
          <svg viewBox={`0 0 ${S} ${S}`} className="w-full max-w-sm" role="img" aria-label={t("reliability")}>
            {[0, 0.25, 0.5, 0.75, 1].map((v) => (
              <g key={v}>
                <line x1={px(0)} x2={px(1)} y1={py(v)} y2={py(v)} stroke="var(--grid)" />
                <text x={P - 6} y={py(v) + 4} fontSize={10} textAnchor="end" fill="var(--muted)">{v * 100}%</text>
                <text x={px(v)} y={S - P + 14} fontSize={10} textAnchor="middle" fill="var(--muted)">{v * 100}%</text>
              </g>
            ))}
            <line x1={px(0)} y1={py(0)} x2={px(1)} y2={py(1)} stroke="var(--axis)" strokeDasharray="4 4" />
            {series.map((s) => (
              <g key={s.key}>
                <polyline fill="none" stroke={s.color} strokeWidth={2} points={s.pts.map((p) => `${px(p.p_mean)},${py(p.freq)}`).join(" ")} />
                {s.pts.map((p) => (
                  <circle key={p.bin} cx={px(p.p_mean)} cy={py(p.freq)} r={4 + 6 * Math.sqrt(p.n / nMax)} fill={s.color} stroke="var(--surface)" strokeWidth={2}>
                    <title>{`${t(`sources.${s.key}`)} · ${t("forecastP")} ${Math.round(p.p_mean * 100)}% → ${t("observedFreq")} ${Math.round(p.freq * 100)}% (n ${p.n})`}</title>
                  </circle>
                ))}
              </g>
            ))}
            <text x={(px(0) + px(1)) / 2} y={S - 4} fontSize={11} textAnchor="middle" fill="var(--ink-2)">{t("forecastP")}</text>
            <text x={10} y={(py(0) + py(1)) / 2} fontSize={11} textAnchor="middle" fill="var(--ink-2)" transform={`rotate(-90 10 ${(py(0) + py(1)) / 2})`}>{t("observedFreq")}</text>
          </svg>
          <ul className="space-y-1 text-sm">
            {series.map((s) => (
              <li key={s.key} className="flex items-center gap-2">
                <span className="inline-block h-3 w-3 rounded-full" style={{ background: s.color }} />{t(`sources.${s.key}`)}
              </li>
            ))}
            <li className="pt-2 text-xs text-muted">{t("lead")}: 1 · ≥ 1 mm</li>
          </ul>
        </div>
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("skillTitle")}</h2>
        <p className="text-sm text-ink-2">{t("skillNote")}</p>
        {curRow && (
          <p className="text-xs text-muted">
            {t("samePeriod", { from: fmtDay(curRow.day_min, locale, { day: "numeric", month: "numeric", year: "numeric" }),
              to: fmtDay(curRow.day_max, locale, { day: "numeric", month: "numeric", year: "numeric" }) })}
          </p>
        )}
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-2">
              <tr><th className="py-1">{t("source")}</th>{leads.map((l) => <th key={l} className="text-right">+{l}</th>)}</tr>
            </thead>
            <tbody>
              {keys.filter((k) => leads.some((l) => cell(k, l))).map((k) => (
                <tr key={k} className="border-t border-line">
                  <td className={`py-1 ${k === "current" ? "font-semibold" : ""}`}>{t(`sources.${k}`)}</td>
                  {leads.map((l) => {
                    const c = cell(k, l);
                    return (
                      <td key={l} className="text-right" title={c ? `n ${c.n}` : ""}
                        style={{ color: c?.bss != null && c.bss < 0 ? "var(--muted)" : undefined }}>
                        {c?.bss == null ? "" : fmtNum(c.bss, locale, 2)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("how")}</h2>
        <p className="text-sm text-ink-2">{t("howText")}</p>
      </section>
    </div>
  );
}
