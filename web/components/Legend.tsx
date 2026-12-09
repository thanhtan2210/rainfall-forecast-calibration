import { SEQ } from "@/lib/format";

/** Chú giải thang xanh: các ô màu kèm khoảng giá trị; tùy chọn mục trạng thái (vòng cảnh báo) và "không có số liệu". */
export default function Legend({ breaks, fmt, title, extras = [] }:
  { breaks: number[]; fmt: (x: number) => string; title: string; extras?: { color: string; label: string; ring?: boolean }[] }) {
  const labels = [`< ${fmt(breaks[0])}`, ...breaks.slice(0, -1).map((b, i) => `${fmt(b)}–${fmt(breaks[i + 1])}`),
    `≥ ${fmt(breaks[breaks.length - 1])}`];
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-2">
      <span className="font-medium text-ink">{title}</span>
      {labels.map((l, i) => (
        <span key={l} className="inline-flex items-center gap-1">
          <span className="inline-block h-3 w-3 rounded-full" style={{ background: SEQ[i] }} />{l}
        </span>
      ))}
      {extras.map((e) => (
        <span key={e.label} className="inline-flex items-center gap-1">
          <span className="inline-block h-3 w-3 rounded-full"
            style={e.ring ? { border: `3px solid ${e.color}` } : { background: e.color }} />{e.label}
        </span>
      ))}
    </div>
  );
}
