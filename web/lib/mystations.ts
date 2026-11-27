/** "Trạm của tôi": tối đa 3 mã trạm trong localStorage của người xem (mỗi trình duyệt riêng; lỗi lưu trữ thì coi như rỗng). */
const KEY = "rl.my-stations";
export const MAX_MY = 3;
const EVT = "rl-my-stations";

export function readMy(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, MAX_MY) : [];
  } catch { return []; }
}

export function writeMy(ids: string[]) {
  try { localStorage.setItem(KEY, JSON.stringify(ids.slice(0, MAX_MY))); } catch { /* chế độ riêng tư: bỏ qua */ }
  window.dispatchEvent(new Event(EVT));
}

/** Ghim / bỏ ghim; khi đã đủ 3 thì trạm cũ nhất bị thay. */
export function toggleMy(id: string) {
  const cur = readMy();
  writeMy(cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id].slice(-MAX_MY));
}

export function onMyChange(fn: () => void) {
  window.addEventListener(EVT, fn);
  window.addEventListener("storage", fn);
  return () => { window.removeEventListener(EVT, fn); window.removeEventListener("storage", fn); };
}

/** Bỏ dấu, viết thường: "Pasir Ris" khớp "pasir", "Bukit Timah" khớp "bukit tim". */
export const norm = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

/** Tìm trạm theo tên khu / mã: mọi từ trong câu tìm phải xuất hiện; khớp đầu tên xếp trước. */
export function searchStations<T extends { station_id: string; station_name: string }>(list: T[], q: string, limit = 8): T[] {
  const words = norm(q).split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const hits = list.filter((s) => {
    const h = norm(`${s.station_name} ${s.station_id}`);
    return words.every((w) => h.includes(w));
  });
  const head = norm(q);
  return hits.sort((a, b) => Number(!norm(a.station_name).startsWith(head)) - Number(!norm(b.station_name).startsWith(head))
    || a.station_name.localeCompare(b.station_name)).slice(0, limit);
}
