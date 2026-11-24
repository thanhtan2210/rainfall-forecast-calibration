"use client";
import { useTranslations } from "next-intl";
import { Link, usePathname } from "@/i18n/navigation";

const ITEMS = [
  { k: "overview", href: "/admin", d: "M4 13h6V4H4zm10 7h6v-9h-6zM4 20h6v-4H4zm10-11h6V4h-6z" },
  { k: "ops", href: "/admin/ops", d: "M3 12h4l2-6 4 12 2-6h6" },
  { k: "models", href: "/admin/models", d: "M4 19V5m0 14h16M8 15l3-4 3 2 5-6" },
  { k: "posts", href: "/admin/posts", d: "M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4" },
  { k: "data", href: "/admin/data", d: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3zm0 0v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3" },
] as const;

/** Thanh bên trang nội bộ (desktop: dọc, dính; điện thoại: hàng ngang cuộn được). */
export default function AdminNav() {
  const t = useTranslations("admin");
  const path = usePathname();
  return (
    <nav aria-label={t("title")} className="card p-2 lg:sticky lg:top-4">
      <div className="hidden px-3 pb-2 pt-1 text-xs font-medium uppercase tracking-wide text-muted lg:block">{t("title")}</div>
      <ul className="flex gap-1 overflow-x-auto lg:flex-col">
        {ITEMS.map((it) => {
          const active = it.href === "/admin" ? path === "/admin" : path.startsWith(it.href);
          return (
            <li key={it.k}>
              <Link href={it.href} aria-current={active ? "page" : undefined}
                className={`flex items-center gap-2.5 whitespace-nowrap rounded-lg px-3 py-2 text-sm ${active ? "font-medium text-ink" : "text-ink-2 hover:bg-page hover:text-ink"}`}
                style={active ? { background: "color-mix(in srgb, var(--series-1) 14%, transparent)" } : undefined}>
                <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke={active ? "var(--series-1)" : "currentColor"} strokeWidth={1.8}
                  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={it.d} /></svg>
                {t(it.k)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
