"use client";
import { useLocale, useTranslations } from "next-intl";
import Logo from "@/components/Logo";
import ThemeToggle from "@/components/ThemeToggle";
import { Link, usePathname } from "@/i18n/navigation";

// Việt Nam (khu vực chính) đứng đầu; các trang Singapore (khu vực phụ) gom sau nhãn "Singapore"
const PAGES = ["vietnam", "vnAlerts", "vnAccuracy", "home", "now", "forecast", "alerts", "history", "accuracy", "blog"] as const;
const HREF: Record<(typeof PAGES)[number], string> = {
  vietnam: "/", vnAlerts: "/vn/alerts", vnAccuracy: "/vn/accuracy", home: "/singapore", now: "/now", forecast: "/forecast", alerts: "/alerts", history: "/history",
  accuracy: "/accuracy", blog: "/blog",
};

export default function Nav() {
  const t = useTranslations("nav");
  const locale = useLocale();
  const path = usePathname();
  return (
    <header className="glass sticky top-0 z-20 border-b border-line">
      <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-1 gap-y-1 px-4 py-2 text-sm">
        <Link href="/" aria-label={t("brand")} className="mr-4 py-0.5"><Logo tagline={t("tagline")} /></Link>
        {/* điện thoại: hàng riêng, một dòng vuốt ngang; màn rộng: nằm giữa logo và nút */}
        <div className="order-last -mx-4 flex w-[calc(100%+2rem)] gap-1 overflow-x-auto px-4 pb-1 whitespace-nowrap [scrollbar-width:none] md:order-none md:mx-0 md:w-auto md:overflow-visible md:p-0">
          {PAGES.map((p) => {
            const active = HREF[p] === "/" ? path === "/" || path.startsWith("/vn/station") : path.startsWith(HREF[p]);
            const link = (
              <Link key={p} href={HREF[p]} aria-current={active ? "page" : undefined}
                className={`shrink-0 rounded-md px-2 py-1 ${active ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`}>
                {t(p)}
              </Link>
            );
            return p === "home"
              ? [<span key="sg-sep" aria-hidden className="mx-1 shrink-0 self-center border-l border-line pl-2 text-xs uppercase tracking-wide text-muted">{t("sgGroup")}</span>, link]
              : link;
          })}
        </div>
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
