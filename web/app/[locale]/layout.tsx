import "../globals.css";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Metadata } from "next";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import Nav from "@/components/Nav";
import { THEME_SCRIPT } from "@/components/ThemeToggle";
import { routing } from "@/i18n/routing";

// Không generateStaticParams: build (Docker) không có Postgres → trang render ở request đầu, rồi cache theo `revalidate` (ISR)

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "meta" });
  return { title: { default: t("title"), template: `%s · ${t("short")}` }, description: t("description") };
}

export default async function LocaleLayout({ children, params }: { children: React.ReactNode; params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  const t = await getTranslations({ locale, namespace: "footer" });
  return (
    <html lang={locale} suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} /></head>
      <body className="min-h-screen">
        <NextIntlClientProvider>
          <Nav />
          <main className="mx-auto max-w-6xl px-4 py-5">{children}</main>
          <footer className="mx-auto max-w-6xl px-4 pb-8 pt-4 text-xs text-muted">{t("text")}</footer>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
