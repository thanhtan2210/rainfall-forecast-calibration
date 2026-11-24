"use client";
import { useLocale, useTranslations } from "next-intl";
import ThemeToggle from "@/components/ThemeToggle";
import { Link, usePathname } from "@/i18n/navigation";

const PAGES = ["home", "now", "forecast", "alerts", "history", "accuracy", "blog"] as const;
const HREF: Record<(typeof PAGES)[number], string> = {
  home: "/", now: "/now", forecast: "/forecast", alerts: "/alerts", history: "/history", accuracy: "/accuracy", blog: "/blog",
};

export default function Nav() {
  const t = useTranslations("nav");
  const locale = useLocale();
  const path = usePathname();
  return (
    <header className="glass sticky top-0 z-20 border-b border-line">
      <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-1 gap-y-1 px-4 py-2 text-sm">
        <Link href="/" className="mr-3 font-semibold text-ink">☂ {t("brand")}</Link>
        {PAGES.map((p) => {
          const active = HREF[p] === "/" ? path === "/" : path.startsWith(HREF[p]);
          return (
            <Link key={p} href={HREF[p]}
              className={`rounded-md px-2 py-1 ${active ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`}>
              {t(p)}
            </Link>
          );
        })}
        <span className="ml-auto flex gap-1">
          <ThemeToggle />
          {(["vi", "en"] as const).map((l) => (
            <Link key={l} href={path} locale={l}
              className={`rounded-md px-2 py-1 ${l === locale ? "font-semibold text-ink" : "text-muted hover:text-ink"}`}>
              {l.toUpperCase()}
            </Link>
          ))}
        </span>
      </nav>
    </header>
  );
}
