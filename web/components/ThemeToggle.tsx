"use client";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

type Mode = "system" | "light" | "dark";
const ORDER: Mode[] = ["system", "light", "dark"];
const GLYPH: Record<Mode, string> = { system: "◐", light: "☀", dark: "☾" };

/** Script chạy trước khi vẽ trang: đặt data-theme từ localStorage để không nháy màu. */
export const THEME_SCRIPT = `try{var m=localStorage.getItem("theme");if(m==="light"||m==="dark")document.documentElement.dataset.theme=m}catch(e){}`;

/** Nút đổi giao diện: theo máy → sáng → tối. Lưu trong localStorage (tiện ích theo người xem). */
export default function ThemeToggle() {
  const t = useTranslations("theme");
  const [mode, setMode] = useState<Mode>("system");
  useEffect(() => {
    try { const m = localStorage.getItem("theme"); if (m === "light" || m === "dark") setMode(m); } catch {}
  }, []);
  const next = () => {
    const m = ORDER[(ORDER.indexOf(mode) + 1) % 3];
    setMode(m);
    if (m === "system") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = m;
    try { if (m === "system") localStorage.removeItem("theme"); else localStorage.setItem("theme", m); } catch {}
  };
  return (
    <button onClick={next} title={t("label", { mode: t(mode) })} aria-label={t("label", { mode: t(mode) })}
      className="rounded-md px-2 py-1 text-ink-2 hover:bg-page hover:text-ink">
      <span aria-hidden="true">{GLYPH[mode]}</span> <span className="hidden sm:inline">{t(mode)}</span>
    </button>
  );
}
