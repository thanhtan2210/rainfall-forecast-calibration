/** Định dạng dùng chung (giờ Singapore, số theo locale) và thang màu xanh tuần tự cho xác suất / lượng mưa. */
export const TZ = "Asia/Singapore";

export function fmtTime(d: Date | string, locale: string, opts: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit" }) {
  return new Intl.DateTimeFormat(locale, { timeZone: TZ, ...opts }).format(new Date(d));
}
/** 'YYYY-MM-DD' (ngày SGT) → chữ, không đổi múi giờ. */
export function fmtDay(day: string, locale: string, opts: Intl.DateTimeFormatOptions = { weekday: "short", day: "numeric", month: "numeric" }) {
  return new Intl.DateTimeFormat(locale, { timeZone: "UTC", ...opts }).format(new Date(day + "T00:00:00Z"));
}
export function fmtNum(x: number | null | undefined, locale: string, digits = 1) {
  if (x == null || Number.isNaN(x)) return "—";
  const r = Math.round(x * 10 ** digits) / 10 ** digits;      // làm tròn trước: số âm rất nhỏ không thành "-0"
  return new Intl.NumberFormat(locale, { maximumFractionDigits: digits, minimumFractionDigits: 0 }).format(r === 0 ? 0 : r);
}
export function fmtPct(p: number | null | undefined, locale: string) {
  if (p == null) return "—";
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(p);
}
/** "Giờ SGT lưu dạng UTC" (serving.obs_hourly.hour_start_sgt) → giờ hiển thị đúng. */
export function fmtShiftedHour(d: Date | string, locale: string) {
  return new Intl.DateTimeFormat(locale, { timeZone: "UTC", hour: "2-digit", minute: "2-digit" }).format(new Date(d));
}

// thang xanh 7 bậc (skill dataviz, sequential blue); bậc 0 = gần như không mưa (nhạt, gần nền)
export const SEQ = ["var(--seq-100)", "var(--seq-200)", "var(--seq-300)", "var(--seq-400)", "var(--seq-500)", "var(--seq-600)", "var(--seq-700)"];
export const SEQ_HEX = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"];
export const PROB_BREAKS = [0.1, 0.25, 0.4, 0.55, 0.7, 0.85]; // 7 khoảng
export const MM_BREAKS = [0.2, 1, 2.5, 5, 10, 20];             // mm (5 phút / giờ / ngày tùy trang)
export function bin(x: number | null | undefined, breaks: number[]) {
  if (x == null) return -1;
  let i = 0;
  while (i < breaks.length && x >= breaks[i]) i++;
  return i;
}
