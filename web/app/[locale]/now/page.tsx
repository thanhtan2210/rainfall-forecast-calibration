import { getTranslations, setRequestLocale } from "next-intl/server";
import LiveMap from "@/components/LiveMap";
import ReplayMap from "@/components/ReplayMap";
import { alertsRecent, latest } from "@/lib/queries";

export const revalidate = 60;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "now" }))("title") };
}

export default async function NowPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("now");
  const th = await getTranslations("home");
  const [rows, alerts] = await Promise.all([latest(), alertsRecent()]);
  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-ink-2">{t("subtitle")}</p>
      </div>
      <LiveMap initial={rows} initialAlerts={alerts.filter((a) => a.active)} height={520} showTop />
      <h2 className="pt-4 text-lg font-medium">{th("replay")}</h2>
      <ReplayMap height={480} />
    </div>
  );
}
