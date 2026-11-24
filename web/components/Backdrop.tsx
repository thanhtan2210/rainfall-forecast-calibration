"use client";
import { usePathname } from "@/i18n/navigation";

/** Nền trang theo nhóm trang (vẽ lại bằng SVG theo 3 mẫu người dùng chọn, không dùng ảnh gốc):
 *  - trang chủ: "diamonds" — khối vuông xoay xanh lam nhạt dần sang trắng
 *  - mưa hiện tại: không vẽ — giữ bầu trời theo thời tiết (body[data-sky], globals.css)
 *  - dự báo, cảnh báo, độ tin cậy: "streaks" — nền xanh ngọc có vệt sáng cong
 *  - lịch sử, trạm: "lowpoly" — đa giác tam giác xanh rêu / be
 *  - nội bộ: "hex" — lưới lục giác xanh nhạt
 *  Lớp phủ .backdrop-veil (globals.css) làm nhạt / tối nền để chữ và thẻ luôn đọc được ở cả hai giao diện. */

type Kind = "streaks" | "lowpoly" | "hex" | "diamonds";

function kindFor(path: string): Kind | null {
  if (path === "/") return "diamonds";
  if (path.startsWith("/now")) return null;
  if (path.startsWith("/admin")) return "hex";
  if (path.startsWith("/history") || path.startsWith("/station")) return "lowpoly";
  return "streaks";
}

// số ngẫu nhiên có hạt giống (cùng hình mỗi lần render, server = client)
function rng(seed: number) {
  let s = seed >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
function mix(c1: string, c2: string, t: number) {
  const p = (c: string, i: number) => parseInt(c.slice(1 + i * 2, 3 + i * 2), 16);
  return `rgb(${[0, 1, 2].map((i) => Math.round(lerp(p(c1, i), p(c2, i), t))).join(",")})`;
}

const W = 1600, H = 1000;

function LowPoly() {
  const r = rng(7), cols = 14, rows = 9, dx = W / cols, dy = H / rows;
  const pts: [number, number][][] = [];
  for (let j = 0; j <= rows; j++) {
    pts.push([]);
    for (let i = 0; i <= cols; i++) {
      const edgeX = i === 0 || i === cols, edgeY = j === 0 || j === rows;
      pts[j].push([i * dx + (edgeX ? 0 : (r() - 0.5) * dx * 0.8), j * dy + (edgeY ? 0 : (r() - 0.5) * dy * 0.8)]);
    }
  }
  // trái-dưới xanh rêu đậm → giữa xám ngọc → phải-trên be
  const stops = ["#2f4a5a", "#5f8789", "#a9b7b0", "#d6cbbb", "#c8b39d"];
  const color = (x: number, y: number) => {
    const t = Math.min(0.999, Math.max(0, 0.75 * (x / W) + 0.25 * (1 - y / H) + (r() - 0.5) * 0.12));
    const k = t * (stops.length - 1), i = Math.floor(k);
    return mix(stops[i], stops[i + 1], k - i);
  };
  const tris: { d: string; f: string }[] = [];
  for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
    const a = pts[j][i], b = pts[j][i + 1], c = pts[j + 1][i], d = pts[j + 1][i + 1];
    const flip = r() > 0.5;
    const t1 = flip ? [a, b, d] : [a, b, c], t2 = flip ? [a, d, c] : [b, d, c];
    for (const t of [t1, t2]) {
      const cx = (t[0][0] + t[1][0] + t[2][0]) / 3, cy = (t[0][1] + t[1][1] + t[2][1]) / 3;
      tris.push({ d: `M${t.map((p) => p.map((v) => v.toFixed(1)).join(" ")).join("L")}Z`, f: color(cx, cy) });
    }
  }
  return <g>{tris.map((t, k) => <path key={k} d={t.d} fill={t.f} stroke={t.f} strokeWidth={0.6} />)}</g>;
}

function Hex() {
  const r = rng(11), R = 46, w = Math.sqrt(3) * R, out: { x: number; y: number; f: string; o: number }[] = [];
  for (let row = -1, y = 0; y < H + R; row++, y = row * R * 1.5) {
    for (let x = (row % 2) * (w / 2) - w; x < W + w; x += w) {
      const t = Math.min(1, Math.max(0, x / W * 0.8 + (r() - 0.5) * 0.35));
      out.push({ x, y, f: mix("#f2f4f6", "#5d7fa3", t * t), o: 0.55 + r() * 0.45 });
    }
  }
  const hex = (cx: number, cy: number) =>
    `M${Array.from({ length: 6 }, (_, i) => { const a = Math.PI / 3 * i + Math.PI / 6; return `${(cx + R * Math.cos(a)).toFixed(1)} ${(cy + R * Math.sin(a)).toFixed(1)}`; }).join("L")}Z`;
  return (
    <g>
      <rect width={W} height={H} fill="#e9edf1" />
      {out.map((h, k) => <path key={k} d={hex(h.x, h.y)} fill={h.f} opacity={h.o} stroke="#ffffff" strokeOpacity={0.5} strokeWidth={1.5} />)}
    </g>
  );
}

/** Khối vuông xoay 45° xanh lam, nhạt dần sang trắng về góc phải-dưới, kèm khung viền trắng mảnh. */
function Diamonds() {
  const r = rng(23);
  const sq = (cx: number, cy: number, s: number) => `M${cx} ${cy - s}L${cx + s} ${cy}L${cx} ${cy + s}L${cx - s} ${cy}Z`;
  const fills: { d: string; o: number; c: string }[] = [];
  for (let k = 0; k < 46; k++) {
    // tập trung dọc dải chéo từ trái-trên xuống giữa-dưới
    const t = r(), cx = lerp(-100, 1250, t) + (r() - 0.5) * 420, cy = lerp(-80, 1050, t) * 0.75 + (r() - 0.5) * 380;
    const s = 90 + r() * 260, fade = Math.max(0, 1 - cx / 1500);
    fills.push({ d: sq(cx, cy, s), o: (0.06 + r() * 0.16) * fade, c: r() > 0.45 ? "#ffffff" : "#1f5fa8" });
  }
  const lines: string[] = [];
  for (let k = 0; k < 14; k++) {
    const t = r(), cx = lerp(0, 1100, t) + (r() - 0.5) * 300, cy = lerp(0, 700, t) + (r() - 0.5) * 300;
    lines.push(sq(cx, cy, 120 + r() * 320));
  }
  return (
    <g>
      <defs>
        <linearGradient id="bd-dm" x1="0" y1="0" x2="1" y2="0.85">
          <stop offset="0" stopColor="#1d5aa6" /><stop offset="0.35" stopColor="#4f8fd0" />
          <stop offset="0.7" stopColor="#b9d3ee" /><stop offset="1" stopColor="#ffffff" />
        </linearGradient>
      </defs>
      <rect width={W} height={H} fill="url(#bd-dm)" />
      {fills.map((f, k) => <path key={k} d={f.d} fill={f.c} opacity={f.o} />)}
      <g fill="none" stroke="#ffffff" strokeWidth={1.6}>
        {lines.map((d, k) => <path key={k} d={d} opacity={0.35 + (k % 3) * 0.15} />)}
      </g>
    </g>
  );
}

function Streaks() {
  return (
    <g>
      <defs>
        <radialGradient id="bd-st" cx="0.7" cy="0.35" r="0.9">
          <stop offset="0" stopColor="#7cc0cf" /><stop offset="0.55" stopColor="#4f9fb2" /><stop offset="1" stopColor="#2c6f82" />
        </radialGradient>
        <filter id="bd-blur" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="6" /></filter>
      </defs>
      <rect width={W} height={H} fill="url(#bd-st)" />
      <g fill="none" stroke="#ffffff" strokeLinecap="round">
        <path d="M-50 360 C 220 470, 360 640, 620 1050" strokeWidth={26} opacity={0.12} filter="url(#bd-blur)" />
        <path d="M-40 380 C 210 480, 340 650, 590 1040" strokeWidth={2} opacity={0.7} />
        <path d="M-60 300 C 260 420, 430 600, 760 1060" strokeWidth={1.2} opacity={0.5} />
        <path d="M-30 440 C 170 520, 300 700, 470 1040" strokeWidth={1.6} opacity={0.45} />
        <path d="M1650 120 C 1400 180, 1180 140, 980 -40" strokeWidth={18} opacity={0.08} filter="url(#bd-blur)" />
        <path d="M1650 140 C 1410 190, 1190 160, 990 -30" strokeWidth={1.2} opacity={0.4} />
      </g>
    </g>
  );
}

export default function Backdrop() {
  const kind = kindFor(usePathname());
  if (!kind) return null;
  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 -z-10">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice" className="h-full w-full">
        {kind === "lowpoly" ? <LowPoly /> : kind === "hex" ? <Hex /> : kind === "diamonds" ? <Diamonds /> : <Streaks />}
      </svg>
      <div className={`backdrop-veil backdrop-veil-${kind} absolute inset-0`} />
    </div>
  );
}
