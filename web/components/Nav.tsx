"use client";
import { useLocale, useTranslations } from "next-intl";
import Logo from "@/components/Logo";
import ThemeToggle from "@/components/ThemeToggle";
import { Link, usePathname } from "@/i18n/navigation";

// Việt Nam là khu vực chính: menu luôn hiện các trang Việt Nam và một mục "Singapore". Các trang con của Singapore
// (khu vực phụ) chỉ hiện khi đang ở trong phần Singapore, để menu không bị lấn át bởi 7 mục Singapore.
const VN = [["vietnam", "/"], ["vnNow", "/vn/now"], ["vnForecast", "/vn/forecast"], ["vnAlerts", "/vn/alerts"],
  ["vnHistory", "/vn/history"], ["vnAccuracy", "/vn/accuracy"]] as const;
const SG = [["home", "/singapore"], ["now", "/now"], ["forecast", "/forecast"], ["alerts", "/alerts"], ["history", "/history"],
  ["accuracy", "/accuracy"], ["blog", "/blog"]] as const;
const SG_PREFIX = ["/singapore", "/now", "/forecast", "/alerts", "/history", "/accuracy", "/blog", "/station"];

export default function Nav() {
  const t = useTranslations("nav");
  const locale = useLocale();
  const path = usePathname();
  const inSg = SG_PREFIX.some((p) => path === p || path.startsWith(`${p}/`));
  return (
    <header className="glass sticky top-0 z-20 border-b border-line">
      <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-1 gap-y-1 px-4 py-2 text-sm">
        <Link href="/" aria-label={t("brand")} className="mr-4 py-0.5"><Logo tagline={t("tagline")} /></Link>
        {/* điện thoại: hàng riêng, một dòng vuốt ngang; màn rộng: nằm giữa logo và nút */}
        <div className="order-last -mx-4 flex w-[calc(100%+2rem)] gap-1 overflow-x-auto px-4 pb-1 whitespace-nowrap [scrollbar-width:none] md:order-none md:mx-0 md:w-auto md:overflow-visible md:p-0">
          {VN.map(([key, href]) => {
            const active = href === "/" ? path === "/" : path.startsWith(href) || (key === "vnForecast" && path.startsWith("/vn/station"));
            return (
              <Link key={key} href={href} aria-current={active ? "page" : undefined}
                className={`shrink-0 rounded-md px-2 py-1 ${active ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`}>
                {t(key)}
              </Link>
            );
          })}
          <span aria-hidden className="mx-1 shrink-0 self-center border-l border-line" />
          {!inSg ? (
            <Link href="/singapore" className="shrink-0 rounded-md px-2 py-1 text-ink-2 hover:bg-page">{t("sgGroup")}</Link>
          ) : (
            <>
              <span className="shrink-0 self-center px-1 text-xs uppercase tracking-wide text-muted">{t("sgGroup")}</span>
              {SG.map(([key, href]) => {
                const active = path.startsWith(href) || (key === "home" && path.startsWith("/station"));
                return (
                  <Link key={key} href={href} aria-current={active ? "page" : undefined}
                    className={`shrink-0 rounded-md px-2 py-1 ${active ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`}>
                    {t(key)}
                  </Link>
                );
              })}
            </>
          )}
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
