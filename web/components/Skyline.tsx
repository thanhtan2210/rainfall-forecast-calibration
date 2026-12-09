import type { State } from "@/lib/story";

/** Minh họa đường chân trời Singapore (SVG tự vẽ, tối giản): khu CBD, vòng quay Singapore Flyer, Marina Bay Sands, Supertree —
 *  bầu trời, mây, mưa, sét đổi theo trạng thái và ngày / đêm. Trang trí (aria-hidden); chữ đặt bên trên luôn màu trắng nên
 *  mọi bầu trời đều đủ tối ở nửa trên. */
const SKY: Record<State, { day: [string, string]; night: [string, string]; far: string; near: string }> = {
  dry: { day: ["#f0923f", "#f7c46c"], night: ["#141c3a", "#36477a"], far: "#e0814a", near: "#b85c35" },
  showers: { day: ["#3f7fae", "#8fbcd4"], night: ["#16223c", "#34506e"], far: "#5b8aa8", near: "#36627f" },
  rain: { day: ["#2d4f73", "#5f84a3"], night: ["#111a2b", "#2a3d55"], far: "#3e5f7d", near: "#253f59" },
  storm: { day: ["#2b2f4a", "#565b7d"], night: ["#0d0f1c", "#2a2d45"], far: "#3c3f5c", near: "#22243a" },
};
const NIGHT_LAYER = { far: "#2a3658", near: "#161d36" };

// toạ độ trong khung 1200 × 320, đáy (mặt nước) ở y = 290
const CBD = [[30, 70, 150], [70, 44, 110], [118, 56, 175], [178, 40, 130], [222, 60, 196], [286, 46, 160], [336, 38, 120]];

function Supertree({ x, h, s = 1 }: { x: number; h: number; s?: number }) {
  const top = 290 - h;
  return (
    <path d={`M${x - 4 * s} 290 L${x - 2 * s} ${top + 14 * s} L${x - 22 * s} ${top} L${x + 22 * s} ${top} L${x + 2 * s} ${top + 14 * s} L${x + 4 * s} 290 Z`} />
  );
}

export default function Skyline({ state, night }: { state: State; night: boolean }) {
  const sky = SKY[state];
  const [c0, c1] = night ? sky.night : sky.day;
  const far = night ? NIGHT_LAYER.far : sky.far, near = night ? NIGHT_LAYER.near : sky.near;
  const id = `sky-${state}-${night ? "n" : "d"}`;
  const cloudy = state !== "dry";
  const rainN = state === "showers" ? 26 : state === "rain" ? 70 : state === "storm" ? 90 : 0;
  return (
    <svg viewBox="0 0 1200 320" preserveAspectRatio="xMidYMax slice" className="absolute inset-0 h-full w-full" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={c0} /><stop offset="1" stopColor={c1} />
        </linearGradient>
      </defs>
      <rect width="1200" height="320" fill={`url(#${id})`} />

      {/* thiên thể */}
      {night ? (
        <g>
          {Array.from({ length: 40 }, (_, i) => (
            <circle key={i} cx={(i * 263) % 1200} cy={12 + ((i * 97) % 150)} r={i % 5 === 0 ? 1.6 : 0.9} fill="#fff" opacity={cloudy ? 0.25 : 0.7} />
          ))}
          <circle cx={1010} cy={70} r={22} fill="#f4f1de" opacity={cloudy ? 0.35 : 0.95} />
          <circle cx={1020} cy={63} r={20} fill={c0} opacity={cloudy ? 0.35 : 0.95} />
        </g>
      ) : (
        <g opacity={cloudy ? 0.35 : 1}>
          <circle cx={1000} cy={95} r={70} fill="#fff" opacity={0.12} />
          <circle cx={1000} cy={95} r={42} fill="#fff3c4" opacity={0.85} />
        </g>
      )}

      {/* mây */}
      {cloudy && (
        <g fill="#fff" opacity={night ? 0.12 : state === "showers" ? 0.45 : 0.22}>
          <ellipse cx={240} cy={60} rx={150} ry={26} /><ellipse cx={330} cy={44} rx={90} ry={26} />
          <ellipse cx={760} cy={80} rx={180} ry={28} /><ellipse cx={860} cy={58} rx={100} ry={30} />
          {state !== "showers" && <><ellipse cx={520} cy={40} rx={200} ry={30} /><ellipse cx={1100} cy={40} rx={160} ry={28} /></>}
        </g>
      )}

      {/* mưa */}
      {rainN > 0 && (
        <g stroke="#dbe9f7" strokeWidth={1.4} strokeLinecap="round" opacity={0.45}>
          {Array.from({ length: rainN }, (_, i) => {
            const x = (i * 173) % 1240, y = 70 + ((i * 59) % 190);
            return <line key={i} x1={x} y1={y} x2={x - 6} y2={y + 18} />;
          })}
        </g>
      )}
      {state === "storm" && (
        <path d="M720 70 l-26 70 h22 l-18 62 l50 -84 h-24 l20 -48z" fill="#ffe27a" opacity={0.9} />
      )}

      {/* lớp xa: CBD */}
      <g fill={far}>
        {CBD.map(([x, w, h], i) => <rect key={i} x={x} y={290 - h} width={w} height={h} />)}
        <path d="M118 115 l28 -18 l28 18z" />{/* mái nhọn */}
        {/* Singapore Flyer */}
        <g fill="none" stroke={far} strokeWidth={5}>
          <circle cx={470} cy={180} r={78} />
          {Array.from({ length: 8 }, (_, i) => {
            const a = (i * Math.PI) / 8;
            return <line key={i} x1={470 + 78 * Math.cos(a)} y1={180 + 78 * Math.sin(a)} x2={470 - 78 * Math.cos(a)} y2={180 - 78 * Math.sin(a)} strokeWidth={1.6} />;
          })}
          <path d="M440 290 L470 180 L500 290" strokeWidth={7} />
        </g>
        {Array.from({ length: 16 }, (_, i) => {
          const a = (i * Math.PI) / 8;
          return <circle key={i} cx={470 + 78 * Math.cos(a)} cy={180 + 78 * Math.sin(a)} r={5} />;
        })}
      </g>

      {/* lớp gần: Marina Bay Sands, ArtScience, Supertree */}
      <g fill={near}>
        {/* ba tháp, hơi loe ở chân */}
        {[640, 704, 768].map((x) => <path key={x} d={`M${x} 290 L${x + 6} 146 L${x + 40} 146 L${x + 46} 290 Z`} />)}
        {/* SkyPark: con thuyền trên nóc, mũi đua ra bên phải */}
        <path d="M624 140 Q622 132 636 131 L842 128 Q868 128 880 134 L880 138 Q860 140 842 141 L636 146 Q624 146 624 140 Z" />
        {/* bảo tàng ArtScience (hoa sen) */}
        <path d="M560 290 Q548 262 566 248 Q572 266 582 272 Q586 244 600 236 Q606 262 604 290 Z" />
        {/* Supertree */}
        <Supertree x={930} h={150} /><Supertree x={985} h={118} s={0.85} /><Supertree x={1040} h={168} s={1.1} />
        <Supertree x={1092} h={104} s={0.8} /><Supertree x={1140} h={132} s={0.95} />
        <path d="M1000 152 Q1040 140 1080 158" fill="none" stroke={near} strokeWidth={3} />{/* cầu treo OCBC */}
        {/* mặt nước */}
        <rect x={0} y={288} width={1200} height={32} />
      </g>
      {night && (
        <g fill="#ffd98a" opacity={0.8}>
          {[652, 716, 780].flatMap((x) => [170, 200, 230, 260].map((y) => <rect key={`${x}-${y}`} x={x + 12} y={y} width={3} height={3} />))}
          {CBD.flatMap(([x, w, h], i) => [0, 1, 2].map((k) => <rect key={`c${i}-${k}`} x={x + 8 + k * (w / 3)} y={300 - h + 20 + k * 28} width={3} height={3} />))}
        </g>
      )}
      {/* lớp tối phía trên để chữ trắng luôn đọc được */}
      <rect width="1200" height="320" fill="url(#shade)" />
      <defs>
        <linearGradient id="shade" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#000" stopOpacity="0.32" /><stop offset="0.6" stopColor="#000" stopOpacity="0.05" /><stop offset="1" stopColor="#000" stopOpacity="0" />
        </linearGradient>
      </defs>
    </svg>
  );
}
