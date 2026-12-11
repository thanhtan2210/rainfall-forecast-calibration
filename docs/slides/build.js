// Dựng slide thuyết trình Rainline từ báo cáo (docs/report_overleaf).
// Chạy: NODE_PATH=<node_modules có pptxgenjs, jszip> SKILL_DIR=<thư mục skill pptx> node build.js <thư mục ra> <thư mục ảnh báo cáo>
const pptxgen = require("pptxgenjs");
const path = require("path");
const { applyTheme } = require(process.env.SKILL_DIR + "/scripts/apply_theme.js");

const OUT = process.argv[2];
const IMG = process.argv[3];
const ARCH = path.join(__dirname, "arch.png");
const BGDIR = path.join(__dirname, "backgrounds");
const bg = (key, v) => ({ path: path.join(BGDIR, `bg_${key}_${v}.png`) });
let bgKey = "title";
const PHOTO = path.join(__dirname, "photos");
// Màu theo chương: pri (chính), dark (khối đậm), tint (nền slide nội dung)
const SECT = {
  title: { pri: "1F7A8C", dark: "0E3B4A", tint: "E3EFF1", icon: "FaCloudRain", photo: "title" },
  s1: { pri: "1D5B8F", dark: "123B5E", tint: "E4EDF6", icon: "FaDatabase", photo: "s1" },
  s2: { pri: "5B4B9A", dark: "3A2F68", tint: "ECE9F5", icon: "FaProjectDiagram", photo: "s2" },
  s3: { pri: "2E7D5B", dark: "1C5039", tint: "E4F2EA", icon: "FaShieldAlt", photo: "s3" },
  s4: { pri: "C4622D", dark: "8A421D", tint: "FBEDE3", icon: "FaChartLine", photo: "s4" },
  s5: { pri: "8E3B66", dark: "5E2543", tint: "F5E8EF", icon: "FaServer", photo: "s5" },
  s6: { pri: "1F7A8C", dark: "0E3B4A", tint: "E3EFF1", icon: "FaFlagCheckered", photo: "end" },
};
let S = SECT.title;
const CREDITS = [
  "Marina Bay: Bijay Chaurasia, CC BY-SA 4.0", "Giọt mưa trên kính: Frank Vincentz, CC BY-SA 3.0",
  "Cầu Helix: Diego Delso, CC BY-SA 4.0", "Giọt nước: Tarasna0922, CC BY-SA 4.0",
  "Radar Doppler Kailasagiri: IM3847, CC BY-SA 4.0", "Phòng máy chủ: Carl Lender, CC BY 2.0",
  "Jewel Changi: Mike Peel, CC BY-SA 4.0", "Ảnh từ Wikimedia Commons; biểu tượng Font Awesome (react-icons)",
];
// icon: react-icons → PNG base64, có bộ nhớ đệm
const React = require("react"), RDS = require("react-dom/server"), FA = require("react-icons/fa"), sharp = require("sharp");
const ICONS = {};
async function prepIcons(names, colors) {
  for (const nm of names) for (const col of colors) {
    const svg = RDS.renderToStaticMarkup(React.createElement(FA[nm], { size: 256, color: "#" + col }));
    const buf = await sharp(Buffer.from(svg)).png().toBuffer();
    ICONS[nm + col] = "image/png;base64," + buf.toString("base64");
  }
}
function iconImg(s, nm, x, y, size, col) {
  s.addImage({ data: ICONS[nm + (col || "FFFFFF")], x, y, w: size, h: size, altText: "" });
}
function badge(s, nm, x, y, d, fill) {
  s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color: fill || S.pri }, line: { type: "none" }, objectName: "vong icon" });
  iconImg(s, nm, x + d * 0.24, y + d * 0.24, d * 0.52);
}
// icon cho thẻ theo tiêu đề
const CARD_ICON = {
  "Hệ quả": "FaLightbulb", "Đầu vào tại 08:00": "FaSatelliteDish", "Mô hình hiệu chỉnh": "FaCogs", "Đầu ra": "FaBullseye",
  "Rò rỉ theo thời gian": "FaHistory", "Đến muộn, bị sửa": "FaClock", "Live = lịch sử": "FaSyncAlt",
  "Velocity": "FaBolt", "Volume": "FaDatabase", "Veracity": "FaExclamationTriangle", "Variety": "FaRandom",
  "Đường chậm": "FaStream", "Đường nhanh": "FaBolt", "Lambda": "FaCodeBranch", "Kappa": "FaStream",
  "Bronze": "FaLayerGroup", "Silver": "FaFilter", "Gold": "FaStar", "Đánh đổi": "FaBalanceScale",
  "Vì sao": "FaQuestion", "Phát biểu": "FaBook", "Thiết kế": "FaDraftingCompass",
  "Vấn đề": "FaExclamationTriangle", "Quy tắc A (khớp 0 vi phạm)": "FaRuler", "Quy tắc B (dùng thật)": "FaShieldAlt",
  "Lập luận": "FaBalanceScale", "Ba giả thiết": "FaListUl", "Vì sao phải độc lập": "FaCheckDouble",
  "14 đặc trưng": "FaTable", "Lượng mưa": "FaTint", "Phục vụ": "FaPaperPlane",
  "Hai lỗi khác nhau": "FaExclamationTriangle", "Cách đọc": "FaBookOpen", "Vì sao đáng chú ý": "FaLightbulb",
  "Đọc đúng con số NEA": "FaInfoCircle", "Biến thêm": "FaThermometerHalf", "Giao thức": "FaLock",
  "Độ trễ: hai con số, hai chế độ": "FaStopwatch", "23/11 · mất mạng nhiều giờ": "FaWifi", "26–27/11 · treo cứng 22 giờ": "FaPowerOff",
  "Bài học": "FaGraduationCap", "Hạn chế": "FaExclamationTriangle", "Tiếp theo": "FaRoad",
};
const ALL_ICONS = [...new Set([...Object.values(CARD_ICON), ...Object.values(SECT).map((x) => x.icon)])];

const THEME = {
  name: "Rainline",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "1B2A33", lt1: "FFFFFF", dk2: "0E3B4A", lt2: "EAF3F5",
    accent1: "1F8A9E", accent2: "F2A541", accent3: "C8553D", accent4: "6C8EA0",
    accent5: "9CC5CF", accent6: "2E5E4E", hlink: "1F8A9E", folHlink: "6C8EA0",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5 in
pres.title = "Hiệu chỉnh dự báo mưa theo trạm bằng kiến trúc xử lý dòng";
pres.subject = "Báo cáo bài tập lớn môn Dữ liệu lớn (CO3137)";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;
const W = 13.333, M = 0.6, CW = W - 2 * M, TOP = 1.5;

// ---------------- layout ----------------
pres.defineSlideMaster({
  title: "Toi",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M, y: 1.7, w: CW, h: 2.0, fontSize: 40, bold: true, color: C.background1, valign: "bottom", align: "left", fontFace: THEME.headFontFace }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: M, y: 3.95, w: CW, h: 2.8, fontSize: 18, color: C.accent5, valign: "top", align: "left" }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "Chuong",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M, y: 3.05, w: 6.1, h: 1.6, fontSize: 38, bold: true, color: C.background1, valign: "middle", align: "left", fontFace: THEME.headFontFace }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: M, y: 4.75, w: 6.1, h: 1.6, fontSize: 19, color: C.accent5, valign: "top", align: "left" }, text: "" } },
  ],
  slideNumber: { x: W - M - 0.6, y: 7.0, w: 0.6, h: 0.3, fontSize: 10, color: C.accent5, align: "right" },
});
pres.defineSlideMaster({
  title: "Noi dung",
  background: { color: C.background1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M, y: 0.35, w: CW - 0.9, h: 0.95, fontSize: 30, bold: true, color: C.text2, valign: "middle", align: "left", fontFace: THEME.headFontFace }, text: "" } },
    { text: { text: "CO3137 · Dữ liệu lớn · Rainline", options: { x: M, y: 7.0, w: 6, h: 0.3, fontSize: 10, color: C.accent4, margin: 0 } } },
  ],
  slideNumber: { x: W - M - 0.6, y: 7.0, w: 0.6, h: 0.3, fontSize: 10, color: C.accent4, align: "right" },
});

let n = 0, section = "";
function cover(s, photo) {
  s.background = { color: "0A2B36" };
  s.addImage({ path: path.join(PHOTO, photo + ".jpg"), x: 0, y: 0, w: W, h: 7.5, sizing: { type: "cover", w: W, h: 7.5 }, altText: "Ảnh nền" });
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: W, h: 7.5, fill: { color: "082630", transparency: 28 }, line: { type: "none" }, objectName: "lop phu" });
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 8.6, h: 7.5, fill: { color: "082630", transparency: 15 }, line: { type: "none" }, objectName: "lop phu trai" });
}
function sec(title, subtitle) {
  section = title;
  pres.addSection({ title });
  bgKey = { "1": "s1", "2": "s2", "3": "s3", "4": "s4", "5": "s5", "6": "s6" }[title[0]] || "title";
  S = SECT[bgKey];
  const s = pres.addSlide({ masterName: "Chuong", sectionTitle: title }); n++;
  s.background = { color: S.dark };
  const px = 7.0;
  s.addImage({ path: path.join(PHOTO, S.photo + ".jpg"), x: px, y: 0, w: W - px, h: 7.5, sizing: { type: "cover", w: W - px, h: 7.5 }, altText: "Ảnh minh họa chương" });
  badge(s, S.icon, M, 1.25, 1.1, S.pri);
  const num = title.split(".")[0];
  s.addText(num, { x: M + 1.35, y: 1.1, w: 3, h: 1.4, fontSize: 72, bold: true, color: S.tint, fontFace: THEME.headFontFace, isTextBox: true, margin: 0, valign: "middle" });
  s.addText(title.replace(/^\d+\.\s*/, ""), { placeholder: "title" });
  if (subtitle) s.addText(subtitle, { placeholder: "body" });
  return s;
}
function content(title) {
  const s = pres.addSlide({ masterName: "Noi dung", sectionTitle: section });
  s.background = { path: path.join(BGDIR, `bg_${bgKey}.png`) };
  badge(s, S.icon, W - M - 0.62, 0.5, 0.62);
  s.addText(title, { placeholder: "title" });
  n++;
  return s;
}

// ---------------- thành phần ----------------
// Thẻ kiểu "Executive Callout": bo góc nhỏ, viền mảnh 0,75 pt, bóng đổ nhẹ (blur 12 pt, distance 3 pt, 85 % trong),
// thanh nhấn 0,06" ở mép trái theo màu chương (accent = false để bỏ thanh)
function box(s, x, y, w, h, fill, name, accent) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.04, fill: { color: fill || C.background2 },
    line: { color: "D9DEE3", width: 0.75 },
    shadow: { type: "outer", color: "1B2A33", opacity: 0.15, blur: 12, offset: 3, angle: 90 }, objectName: name || "khoi" });
  if (accent !== false) s.addShape(pres.shapes.RECTANGLE, { x: x + 0.01, y: y + 0.06, w: 0.06, h: h - 0.12, fill: { color: accent || S.pri },
    line: { type: "none" }, objectName: "thanh nhan" });
}
function card(s, x, y, w, h, head, body, opt = {}) {
  box(s, x, y, w, h, opt.fill || "FFFFFF", "the " + head);
  const ic = opt.icon === false ? null : (opt.icon || CARD_ICON[head]);
  if (ic && h >= 1.3) {
    badge(s, ic, x + 0.2, y + 0.2, 0.55);
    x += 0.7; w -= 0.7;
  }
  const runs = [];
  if (opt.tag) runs.push({ text: opt.tag + "  ", options: { bold: true, color: opt.tagColor || S.pri, fontSize: opt.headSize || 19 } });
  runs.push({ text: head, options: { bold: true, color: C.text2, fontSize: opt.headSize || 19, breakLine: !!body } });
  if (body) runs.push({ text: body, options: { color: C.text1, fontSize: opt.bodySize || 16 } });
  s.addText(runs, { x: x + 0.2, y: y + 0.15, w: w - 0.4, h: h - 0.3, valign: opt.valign || "top", isTextBox: true, paraSpaceAfter: 4, margin: 0 });
}
function stat(s, x, y, w, big, label, color, size) {
  s.addText(big, { x, y, w, h: 0.95, fontSize: size || 46, bold: true, color: color || S.pri, fontFace: THEME.headFontFace, isTextBox: true, margin: 0, valign: "bottom" });
  s.addText(label, { x, y: y + 1.0, w, h: 0.8, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "top" });
}
// Ô "Quyết định": nền hổ phách nhạt, nhãn đậm — motif lặp lại trên mọi slide có quyết định thiết kế
function decision(s, x, y, w, h, text, num) {
  box(s, x, y, w, h, "FDF0DB", "quyet dinh", "E39A2F");
  const runs = [{ text: "QUYẾT ĐỊNH  ", options: { bold: true, color: "B9741A", fontSize: 14 } }];
  if (num) runs.push({ text: num + "  ", options: { bold: true, color: C.accent3, fontSize: 17 } });
  runs.push({ text, options: { color: C.text1, fontSize: 17 } });
  s.addText(runs, { x: x + 0.2, y, w: w - 0.4, h, valign: "middle", isTextBox: true, margin: 0 });
}
function note(s, x, y, w, h, text) {
  s.addText(text, { x, y, w, h, fontSize: 14, italic: true, color: C.accent4, isTextBox: true, margin: 0, valign: "top" });
}
function arrow(s, x1, y1, x2, y2, color) {
  s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
    flipH: x2 < x1, flipV: y2 < y1, line: { color: color || C.accent4, width: 2, endArrowType: "triangle" }, objectName: "mui ten" });
}
// chuỗi khối nằm ngang nối bằng mũi tên
function flow(s, items, y, h, opt = {}) {
  const gap = opt.gap || 0.45, k = items.length, bw = (CW - gap * (k - 1)) / k;
  items.forEach((it, i) => {
    const x = M + i * (bw + gap);
    card(s, x, y, bw, h, it[0], it[1], { fill: it[2], headSize: opt.headSize || 18, bodySize: opt.bodySize || 15 });
    if (i < k - 1) arrow(s, x + bw + 0.05, y + h / 2, x + bw + gap - 0.05, y + h / 2);
  });
}
function table(s, rows, x, y, w, colW, opt = {}) {
  s.addTable(rows.map((r, i) => r.map((c, j) => ({ text: c, options: {
    bold: i === 0 || (opt.boldCol === j), color: i === 0 ? HEX.lt1 : (opt.colColor && opt.colColor(i, j, c)) || HEX.dk1,
    fill: { color: i === 0 ? S.dark : (opt.rowFill && opt.rowFill(i)) || (i % 2 ? HEX.lt2 : HEX.lt1) }, fontSize: opt.size || 15, valign: "middle",
    fontFace: opt.mono === j && i > 0 ? "Consolas" : undefined, align: opt.align ? opt.align[j] : "left" } }))),
  { x, y, w, colW, rowH: opt.rowH || 0.5, border: { type: "solid", pt: 0.5, color: "D6E3E6" }, margin: [0.04, 0.12, 0.04, 0.12] });
}
const AX = { catAxisLabelColor: HEX.dk1, valAxisLabelColor: HEX.accent4, catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt",
  dataLabelFontFace: "+mn-lt", titleFontFace: "+mn-lt", legendFontFace: "+mn-lt", catAxisLabelFontSize: 13, valAxisLabelFontSize: 11,
  dataLabelFontSize: 12, dataLabelColor: HEX.dk1, valGridLine: { color: "D6E3E6", size: 0.5 }, catGridLine: { style: "none" }, titleColor: HEX.dk2, titleFontSize: 15 };

// =====================================================================
// MỞ ĐẦU
async function buildAll() {
section = "Mở đầu"; pres.addSection({ title: section });
{
  const s = pres.addSlide({ masterName: "Toi", sectionTitle: section }); n++;
  cover(s, "title");
  s.addText("Hiệu chỉnh dự báo mưa theo trạm bằng kiến trúc xử lý dòng", { placeholder: "title" });
  s.addText([
    { text: "Rainline · Báo cáo bài tập lớn môn Dữ liệu lớn (CO3137), lớp L01", options: { breakLine: true } },
    { text: "GVHD: Nguyễn Quang Hùng", options: { breakLine: true } },
    { text: "Trần Gia Bảo Anh · Nguyễn Tiến Bách · Đặng Thanh Vũ · Phan Thanh Tấn", options: { breakLine: true } },
    { text: "quantumenia.taila0fc26.ts.net:10000", options: { color: C.accent2, bold: true } },
  ], { placeholder: "body" });
  s.addNotes("Đề tài: dự báo xác suất mưa cho từng trạm đo ở Singapore, hạn 1–7 ngày, chạy trên pipeline xử lý dòng và công bố trên một trang web đang hoạt động.");
}
{
  const s = content("Nội dung trình bày");
  const parts = [["1", "Bài toán và dữ liệu", "Vì sao dự báo thô không đủ; nguồn dữ liệu"], ["2", "Kiến trúc", "Kappa + lakehouse, chu kỳ 15 phút"],
    ["3", "Tính đúng", "MERGE lũy đẳng, chống rò rỉ, kiểm chứng"], ["4", "Mô hình và kết quả", "Offline, trực tuyến, thí nghiệm"],
    ["5", "Vận hành và web", "Số đo trên server, tự phục hồi"], ["6", "Kết luận", "Bài học, hạn chế, hướng tiếp"]];
  const cw = (CW - 0.6) / 3, ch = 2.35;
  parts.forEach((p, i) => {
    const x = M + (i % 3) * (cw + 0.3), y = TOP + 0.1 + Math.floor(i / 3) * (ch + 0.3);
    const T = SECT["s" + p[0]];
    box(s, x, y, cw, ch, "FFFFFF", "muc " + p[0], T.pri);
    badge(s, T.icon, x + 0.25, y + 0.3, 0.8, T.pri);
    s.addText(p[0], { x: x + 1.2, y: y + 0.25, w: 1.2, h: 0.9, fontSize: 40, bold: true, color: T.pri, fontFace: THEME.headFontFace, valign: "middle", isTextBox: true, margin: 0 });
    s.addText([{ text: p[1], options: { bold: true, fontSize: 20, color: C.text2, breakLine: true } }, { text: p[2], options: { fontSize: 15, color: C.text1 } }],
      { x: x + 0.25, y: y + 1.2, w: cw - 0.5, h: 1.0, valign: "top", isTextBox: true, margin: 0 });
  });
  s.addNotes("Sáu phần, theo đúng cấu trúc báo cáo. Phần 3 và 4 là trọng tâm.");
}

// =====================================================================
sec("1. Bài toán và dữ liệu", "Mô hình thời tiết toàn cầu quá thô để dự báo cho từng trạm");
{
  const s = content("Mô hình toàn cầu quá thô cho một hòn đảo 50 × 27 km");
  const cw = (CW - 0.6) / 3;
  stat(s, M, TOP, cw, "9–25 km", "độ phân giải của 5 mô hình NWP (ECMWF IFS, AIFS, GFS, GEM, JMA)");
  stat(s, M + cw + 0.3, TOP, cw, "64 / 89", "trạm nhận cùng một giá trị dự báo từ một ô lưới IFS");
  stat(s, M + 2 * (cw + 0.3), TOP, cw, "56–88 %", "số ngày mô hình báo “mưa ≥ 1 mm”; thực tế chỉ 35,1 %", C.accent3);
  s.addChart(pres.charts.BAR, [{ name: "Số ô lưới", labels: ["IFS", "GFS", "GEM", "JMA", "AIFS"], values: [4, 7, 6, 3, 4] }], {
    x: M, y: 3.55, w: 6.2, h: 3.3, barDir: "bar", showValue: true, dataLabelPosition: "outEnd", chartColors: [S.pri],
    showLegend: false, showTitle: true, title: "Số ô lưới phủ 89 trạm", valAxisMinVal: 0, valAxisMaxVal: 8, valAxisHidden: true, ...AX,
  });
  card(s, M + 6.5, 3.6, CW - 6.5, 3.2, "Hệ quả",
    "Mọi khác biệt giữa các trạm trong dự báo phải đến từ khí hậu riêng của trạm và mưa vừa đo, không đến từ mô hình NWP. " +
    "Mô hình lại báo mưa quá thường xuyên. Cần một lớp hiệu chỉnh thống kê (MOS) cho từng trạm.");
  s.addNotes("Mô hình toàn cầu có ô lưới 9–25 km; với IFS, 64 trên 89 trạm dùng chung một giá trị. Mô hình báo mưa 56–88% số ngày so với 35% thật. Hai lỗi: không phân biệt được trạm và báo mưa quá nhiều.");
}
{
  const s = content("Bài toán: xác suất mưa cho từng trạm, từng hạn");
  const y = TOP + 0.3, h = 2.0;
  card(s, M, y, 3.6, h, "Đầu vào tại 08:00", "Dự báo của 5 mô hình; mưa đã đo trước 07:50");
  arrow(s, M + 3.65, y + h / 2, M + 4.25, y + h / 2);
  card(s, M + 4.3, y, 3.4, h, "Mô hình hiệu chỉnh", "Học trên 20 tháng dự báo quá khứ và quan trắc", { fill: "DCEFF2" });
  arrow(s, M + 7.75, y + h / 2, M + 8.35, y + h / 2);
  card(s, M + 8.4, y, CW - 8.4, h, "Đầu ra", "P(mưa ≥ 1 / 10 / 25 mm) và lượng mưa, ~90 trạm × hạn 1–7 ngày");
  box(s, M, 4.2, CW, 1.15, "FBEAE6", "rang buoc", "C8553D");
  s.addText([{ text: "Ràng buộc cứng  ", options: { bold: true, color: C.accent3 } },
    { text: "chỉ được dùng thông tin đã thực sự có tại 08:00. Vi phạm ràng buộc này cho kết quả kiểm định đẹp giả tạo." }],
  { x: M + 0.2, y: 4.2, w: CW - 0.4, h: 1.15, fontSize: 18, color: C.text1, valign: "middle", isTextBox: true, margin: 0 });
  const tw = (CW - 0.6) / 3;
  [["Rò rỉ theo thời gian", "Open-Meteo không ghi lần chạy nào sinh ra giá trị"], ["Đến muộn, bị sửa", "4 trạm sau 2 phút, 85 trạm sau 7 phút; NEA sửa số cũ"], ["Live = lịch sử", "Học trên lịch sử, phục vụ trên live: phải xử lý giống hệt"]]
    .forEach((t, i) => card(s, M + i * (tw + 0.3), 5.6, tw, 1.2, t[0], t[1], { headSize: 17, bodySize: 15 }));
  s.addNotes("Bài toán có ba khó khăn chính, mỗi khó khăn dẫn tới một quyết định thiết kế ở phần sau: quy tắc B cho rò rỉ, MERGE lũy đẳng cho dữ liệu đến muộn, Kappa cho live = lịch sử.");
}
{
  const s = content("Dữ liệu: bốn chữ V đều đo được");
  const cw = (CW - 0.9) / 4;
  stat(s, M, TOP, cw, "~90", "trạm NEA gửi mưa 5 phút; lịch sử từ 12/2016");
  stat(s, M + (cw + 0.3), TOP, cw, "18,3 tr", "bản ghi mưa 5 phút giai đoạn 2024–2026");
  stat(s, M + 2 * (cw + 0.3), TOP, cw, "21,6 tr", "bản ghi dự báo theo giờ, 5 mô hình × 24 ô");
  stat(s, M + 3 * (cw + 0.3), TOP, cw, "4,3 GB", "dữ liệu trên server; Postgres 426 MB");
  const items = [["Velocity", "Mưa đến theo hai đợt mỗi 5 phút; 18 lần chạy mô hình mới mỗi ngày"],
    ["Volume", "Lịch sử 2016–2026 cỡ 50–95 triệu bản ghi quan trắc"],
    ["Veracity", "NEA sửa số cũ; 113 mã trạm khác nhau; 28 ngày API rỗng"],
    ["Variety", "Sự kiện theo trạm, lưới theo lần chạy, bản tin chữ theo vùng"]];
  items.forEach((it, i) => card(s, M + i * (cw + 0.3), 3.7, cw, 2.9, it[0], it[1], { headSize: 21, bodySize: 16 }));
  s.addNotes("Cả bốn đặc trưng dữ liệu lớn đều có số đo cụ thể. Veracity là khó nhất: dữ liệu đến muộn và bị sửa.");
}

// =====================================================================
sec("2. Kiến trúc", "Một đường xử lý dòng cho cả dữ liệu live và dữ liệu lịch sử");
{
  const s = content("Kappa + lakehouse trên một server");
  const ih = 5.35, iw = ih * 1375 / 935;
  s.addImage({ path: ARCH, x: M, y: TOP - 0.05, w: iw, h: ih, altText: "Sơ đồ kiến trúc: nguồn, producer, Kafka, chu kỳ Spark, Delta, Postgres, web" });
  const tx = M + iw + 0.3, tw = W - M - tx;
  card(s, tx, TOP - 0.05, tw, 2.55, "Đường chậm", "Kafka → chu kỳ Spark 15 phút → Delta → Postgres → web. Dự báo, điểm, lịch sử.", { bodySize: 15 });
  card(s, tx, TOP + 2.75, tw, 2.55, "Đường nhanh", "rf-alert đọc thẳng Kafka: mưa hiện tại mỗi 30 giây, cảnh báo mưa lớn.", { fill: "E8F6EC", bodySize: 15 });
  s.addNotes("Dữ liệu lịch sử được phát lại qua cùng topic Kafka với dữ liệu live, nên Spark không phân biệt nguồn. Delta là bản chính; Postgres chỉ là bản sao cho web.");
}
{
  const s = content("Vì sao Kappa chứ không phải Lambda");
  const cw = (CW - 0.3) / 2;
  card(s, M, TOP, cw, 3.2, "Lambda", "• Hai đường: batch và speed\n• Cùng logic viết hai lần, dễ lệch\n• Live = lịch sử chỉ được kiểm, không được bảo đảm\n• Hai hệ chạy thường trực", { fill: "F2F2F2", headSize: 22, bodySize: 17 });
  card(s, M + cw + 0.3, TOP, cw, 3.2, "Kappa", "• Một đường streaming; replay đi qua cùng mã\n• Live = lịch sử vì chúng là một mã\n• Sửa số cũ: MERGE theo khóa, tính lại khóa bị chạm\n• Một broker; Spark chỉ chạy trong chu kỳ", { headSize: 22, bodySize: 17 });
  decision(s, M, 5.0, CW, 1.0, "Chọn Kappa: yêu cầu live = lịch sử là yêu cầu về tính đúng, không phải hiệu năng. Lưu lượng live chỉ ~26 nghìn bản ghi/ngày nên không cần tầng batch.", "26k/ngày");
  note(s, M, 6.2, CW, 0.6, "Huấn luyện vẫn là batch trên bảng gold, nhưng chỉ đọc kết quả của đường streaming.");
  s.addNotes("Với Lambda, hai cài đặt chỉ có thể được kiểm là giống nhau; với Kappa chúng là một mã. Phần còn phải chứng minh chỉ là: mã đó cho cùng kết quả bất kể thứ tự dữ liệu đến.");
}
{
  const s = content("Lakehouse ba tầng bronze → silver → gold");
  flow(s, [
    ["Bronze", "Bản ghi thô đã chuẩn hóa, chỉ ghi thêm, kèm vị trí Kafka", "F9E3CF"],
    ["Silver", "Khử trùng lặp theo khóa tự nhiên, đếm số lần sửa; cờ QC riêng", "E3E8EA"],
    ["Gold", "Mưa ngày theo trạm, dự báo ngày, bảng huấn luyện, dự báo đã phát hành, điểm", "FBF0B8"],
  ], TOP + 0.1, 2.3, { bodySize: 16, headSize: 21 });
  const cw = (CW - 0.6) / 3;
  stat(s, M, 4.15, cw, "222 197", "(trạm, ngày) mưa trong gold 2016–2026; 207 127 có nhãn hợp lệ");
  stat(s, M + cw + 0.3, 4.15, cw, "372 294", "dòng bảng huấn luyện: trạm × ngày phát hành × hạn");
  stat(s, M + 2 * (cw + 0.3), 4.15, cw, "274 / 288", "mốc 5 phút tối thiểu (95 %) để một ngày được dùng làm nhãn");
  note(s, M, 6.25, CW, 0.6, "Mọi thời gian lưu theo UTC; ngày nghiệp vụ là ngày giờ Singapore tính theo đầu khoảng, nên quan trắc và dự báo khớp nhau từng giờ.");
  s.addNotes("Delta Lake cho MERGE có giao dịch và Change Data Feed, để các bước sau chỉ đọc những dòng vừa đổi. Ngưỡng 274/288 mốc giữ sai số nhãn nhỏ mà vẫn giữ phần lớn dữ liệu.");
}
{
  const s = content("Chạy Spark theo chu kỳ 15 phút thay vì thường trực");
  s.addChart(pres.charts.BAR, [{ name: "RAM (GB)", labels: ["Spark thường trực", "Chu kỳ: lúc rảnh", "Chu kỳ: chu kỳ rỗng", "Chu kỳ: replay 3 ngày"], values: [1.9, 0, 0.8, 1.6] }], {
    x: M, y: TOP, w: 6.6, h: 4.2, barDir: "col", showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0",
    chartColors: [HEX.accent3], showLegend: false, showTitle: true, title: "RAM Spark (GB) trên server 5,8 GB dùng chung", valAxisMinVal: 0, valAxisMaxVal: 2.4, ...AX,
  });
  const x2 = M + 6.9, w2 = W - M - x2;
  stat(s, x2, TOP, w2, "191 s", "trung vị thời gian một chu kỳ; p95 278 s, dưới khoảng cách 900 s");
  card(s, x2, TOP + 2.05, w2, 2.15, "Đánh đổi", "Dự báo và điểm trễ thêm tối đa 15 phút. Chấp nhận được: dự báo mới chỉ có vài lần mỗi ngày; mưa hiện tại đi đường nhanh.", { bodySize: 15 });
  decision(s, M, 5.95, CW, 0.9, "Spark khởi động mỗi 15 phút, chạy 4 bước trong 1 JVM rồi thoát. RAM lúc rảnh từ 1,9 GB xuống 0.", "1,9 → 0 GB");
  s.addNotes("Ba job thường trực không vừa giới hạn container 2,3 GB. Chạy theo chu kỳ chỉ làm được vì các job không giữ trạng thái, nhờ đã bỏ watermark (phần sau).");
}

// =====================================================================
sec("3. Tính đúng", "Kết quả không phụ thuộc thứ tự đến; không rò rỉ thông tin tương lai");
{
  const s = content("Watermark âm thầm làm mất dữ liệu phát lại");
  stat(s, M, TOP, 5.2, "24 832 / 24 832", "bản ghi của một ngày phát lại bị loại, không có log, khi job đang chạy live với watermark 2 giờ", C.accent3, 48);
  card(s, M + 5.6, TOP, CW - 5.6, 2.2, "Vì sao", "Watermark bỏ mọi bản ghi có event time cũ hơn ngưỡng. Dữ liệu lịch sử phát lại và số NEA sửa sau đều bị coi là “quá muộn”.");
  flow(s, [
    ["1. Ghi bronze", "Chỉ ghi thêm", "F9E3CF"], ["2. Khử trùng trong lô", "Giữ bản ingest_time mới nhất"],
    ["3. MERGE silver", "Theo khóa tự nhiên", "E3E8EA"], ["4. Tính lại gold", "Toàn bộ khóa bị chạm", "FBF0B8"],
  ], 4.0, 1.4, { headSize: 17, bodySize: 15 });
  decision(s, M, 5.75, CW, 1.05, "Bỏ watermark. Tính đúng dựa vào MERGE lũy đẳng và tính lại khóa bị chạm. Lợi ích phụ: job không giữ trạng thái, nên chạy được theo chu kỳ.", "0 bản ghi mất");
  s.addNotes("Thí nghiệm phản chứng: job đang live ở 30/9, phát lại ngày 15/9 thì mất toàn bộ. Mẫu xử lý mới gồm bốn bước, dùng chung cho mọi job Spark.");
}
{
  const s = content("Mệnh đề 1: kết quả không phụ thuộc thứ tự đến");
  card(s, M, TOP, 6.0, 2.6, "Phát biểu", "Nếu (A1) cùng khóa và ingest_time thì cùng giá trị, và (A2) silver luôn lưu ingest_time mới nhất, thì silver giữ giá trị của bản mới nhất và gold = f(silver), dù dữ liệu đến theo thứ tự nào, bao nhiêu lần.", { bodySize: 16 });
  card(s, M, TOP + 2.85, 6.0, 1.45, "Hệ quả", "Live, replay, đến muộn và NEA sửa số đều cho cùng một kết quả: “effectively-once” dù Kafka giao ít nhất một lần.", { bodySize: 16 });
  const x2 = M + 6.4, w2 = W - M - x2;
  s.addText("Viết chứng minh làm lộ một lỗi thật", { x: x2, y: TOP, w: w2, h: 0.5, fontSize: 19, bold: true, color: C.text2, isTextBox: true, margin: 0 });
  [["08:01", "giá trị 0", "đến trước"], ["08:03", "giá trị 0", "đến thứ hai; mã cũ không nâng ingest_time"], ["08:02", "giá trị 0,2", "đến muộn nhất"]].forEach((st, i) => {
    const y = TOP + 0.7 + i * 0.95;
    s.addShape(pres.shapes.OVAL, { x: x2, y: y + 0.05, w: 0.6, h: 0.6, fill: { color: i === 2 ? C.accent2 : S.pri }, line: { type: "none" }, objectName: "buoc " + (i + 1) });
    s.addText(String(i + 1), { x: x2, y: y + 0.05, w: 0.6, h: 0.6, fontSize: 16, bold: true, color: C.background1, align: "center", valign: "middle", isTextBox: true, margin: 0 });
    s.addText([{ text: st[0] + " · " + st[1], options: { bold: true, breakLine: true } }, { text: st[2], options: { color: C.accent4 } }],
      { x: x2 + 0.8, y, w: w2 - 0.8, h: 0.75, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "middle" });
  });
  decision(s, M, 5.9, CW, 0.95, "Sửa MERGE: luôn nâng ingest_time khi bản mới hơn. Kiểm lại trên server bằng đúng phản ví dụ.", "0,2 → 0");
  s.addNotes("Mọi phép kiểm streaming = batch đều PASS nhưng không phủ kịch bản này. Khi viết chứng minh phải nêu giả thiết A2, và mã cũ không thỏa nó. Mã cũ cho kết quả 0,2, mã mới cho 0 — đúng.");
}
{
  const s = content("Bloom filter: lọc trùng trước khi vào Kafka");
  stat(s, M, TOP, 3.6, "3,2 triệu", "bản ghi/ngày nếu gửi hết (mỗi bản ghi được poll lại ~25 lần)", C.accent3);
  arrow(s, M + 3.7, TOP + 0.5, M + 4.5, TOP + 0.5, C.accent4);
  stat(s, M + 4.6, TOP, 3.6, "26 nghìn", "bản ghi/ngày thực sự gửi: chỉ bản mới hoặc đổi giá trị");
  card(s, M + 8.6, TOP, CW - 8.6, 2.0, "Thiết kế", "n = 5 000, p = 0,1 % → m = 71 888 bit (~9 KB), k = 10 hàm băm", { bodySize: 15 });
  flow(s, [["Bản ghi mới từ API", "khóa trạm | mốc | giá trị"], ["Bloom: “chưa thấy”", "chắc chắn mới → gửi ngay", "E8F6EC"], ["Bloom: “có thể đã thấy”", "tra cache 2,5 giờ"]], 3.85, 1.45, { headSize: 17, bodySize: 15 });
  decision(s, M, 5.6, CW, 1.2, "Xoay vòng Bloom mỗi 2,5 giờ, bằng cửa sổ cache: tập bản ghi gửi đi giống hệt khi chỉ dùng cache. Dương tính giả đo được 0,0985 % so với thiết kế 0,1 %.", "0,0985 %");
  s.addNotes("Bloom filter không có âm tính giả, nên “chưa thấy” là chắc chắn mới. Kiểm thử 5/5 PASS, kể cả khi cố tình đặt Bloom quá nhỏ.");
}
{
  const s = content("Rò rỉ: không được dùng dự báo “chưa tồn tại”");
  s.addText("issue_time = init_time + 12 giờ", { x: M, y: TOP, w: CW, h: 0.65, fontSize: 28, bold: true, color: S.pri, fontFace: THEME.headFontFace, isTextBox: true, margin: 0 });
  const y0 = TOP + 1.35, x0 = M + 0.4, x1 = W - M - 0.4, sc = (x1 - x0) / 13;
  s.addShape(pres.shapes.LINE, { x: x0, y: y0, w: x1 - x0, h: 0, line: { color: C.accent4, width: 2 }, objectName: "truc thoi gian" });
  [[0, "init: lần chạy bắt đầu", HEX.dk2], [6.0, "GFS công bố (6,0 h)", HEX.accent4], [7.7, "IFS (7,7 h)", HEX.accent4], [9.5, "JMA (9,5 h)", HEX.accent4], [12, "issue_time (12 h)", HEX.accent2]].forEach(([t, lab, col], i) => {
    const x = x0 + t * sc;
    s.addShape(pres.shapes.OVAL, { x: x - 0.14, y: y0 - 0.14, w: 0.28, h: 0.28, fill: { color: col }, line: { type: "none" }, objectName: "moc " + lab });
    s.addText(lab, { x: x - 1.1, y: y0 + (i % 2 ? -0.75 : 0.25), w: 2.2, h: 0.5, fontSize: 14, color: C.text1, align: "center", isTextBox: true, margin: 0 });
  });
  const cw = (CW - 0.6) / 3;
  card(s, M, 3.85, cw, 1.85, "Vấn đề", "Open-Meteo trả previous_dayN nhưng không nói lần chạy nào sinh ra giá trị.");
  card(s, M + cw + 0.3, 3.85, cw, 1.85, "Quy tắc A (khớp 0 vi phạm)", "Dựa vào hạn dự báo hiện nay, không kiểm được cho 2024–2025.");
  card(s, M + 2 * (cw + 0.3), 3.85, cw, 1.85, "Quy tắc B (dùng thật)", "Chu kỳ mới nhất trên lưới 00/06/12/18Z có thể sinh ra giá trị; không dùng hạn.", { fill: "DCEFF2" });
  decision(s, M, 5.95, CW, 0.9, "Độ trễ giả định 12 giờ, lớn hơn mọi độ trễ thật đo được (tối đa 9,5 giờ): biên an toàn 2,5 giờ.", "+2,5 h");
  s.addNotes("Một bản ghi chỉ được ghép vào lần phát hành I khi issue_time ≤ I. Phép thử phản chứng dời mốc ±6 giờ cho 37–90% vi phạm, nên con số 0 vi phạm của quy tắc A có ý nghĩa.");
}
{
  const s = content("Mệnh đề 2: quy tắc B chỉ mất thông tin, không rò rỉ");
  card(s, M, TOP, 6.2, 2.6, "Lập luận", "Lần chạy thật nằm trong tập mà B xét, và B chọn phần tử muộn nhất. Vậy init_B ≥ init thật, nên issue_time_B = init_B + 12 h ≥ init thật + độ trễ thật = lúc dữ liệu thật sự có.", { bodySize: 17 });
  card(s, M, TOP + 2.85, 6.2, 1.5, "Ba giả thiết", "B1 kiểm 0 vi phạm trên 12 ngày · B2 đúng theo lịch chạy · B3 đo trên các lần chạy hiện nay", { bodySize: 15 });
  s.addChart(pres.charts.BAR, [{ name: "% giờ bị mất", labels: ["IFS", "JMA", "GFS", "GEM", "AIFS"], values: [6.3, 9.4, 0, 0, 0] }], {
    x: M + 6.5, y: TOP, w: CW - 6.5, h: 4.3, barDir: "col", showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0",
    chartColors: [HEX.accent2], showLegend: false, showTitle: true, title: "Chi phí: % số giờ ở hạn xa bị coi là chưa có", valAxisMinVal: 0, valAxisMaxVal: 12, ...AX,
  });
  decision(s, M, 6.0, CW, 0.85, "Chấp nhận mất 6–9 % số giờ ở hạn xa của hai mô hình để đổi lấy bảo đảm không rò rỉ.", "6,3 % / 9,4 %");
  s.addNotes("Sai lệch của quy tắc B chỉ đi theo một chiều: coi dữ liệu có muộn hơn thực tế. Chi phí đo được nhỏ và chỉ ở IFS, JMA.");
}
{
  const s = content("Hạn 6–7 bị giới hạn bởi dữ liệu, không phải mô hình");
  s.addChart(pres.charts.BAR, [{ name: "% (ngày, hạn) đủ 24 giờ", labels: ["1", "2", "3", "4", "5", "6", "7"], values: [100, 100, 100, 99, 99, 0, 0] }], {
    x: M, y: TOP, w: 6.8, h: 4.3, barDir: "col", showValue: true, dataLabelPosition: "outEnd", chartColors: [S.pri],
    showLegend: false, showTitle: true, title: "% (ngày, hạn) có đủ 24 giờ dự báo, theo hạn", valAxisMinVal: 0, valAxisMaxVal: 115, valAxisHidden: true, ...AX,
  });
  card(s, M + 7.1, TOP, CW - 7.1, 2.0, "Vì sao", "Với độ trễ 12 giờ, hạn 6 thiếu giờ cuối, hạn 7 vượt hẳn phạm vi Previous Runs.", { bodySize: 15 });
  stat(s, M + 7.1, TOP + 2.3, (CW - 7.4) / 2, "0,054", "BSS của cal-far (mô hình riêng hạn 6–7)");
  stat(s, M + 7.1 + (CW - 7.4) / 2 + 0.3, TOP + 2.3, (CW - 7.4) / 2, "−0,023", "BSS của phương án trộn cố định", C.accent3);
  decision(s, M, 6.0, CW, 0.85, "Hạn 6–7 dùng mô hình riêng cal-far và luôn gắn nhãn “độ tin cậy thấp” trên web.", "0,054 > −0,023");
  s.addNotes("Hạn 1–5 có đủ dữ liệu gần như 100%, hạn 6–7 thì 0% (trừ GEM ở hạn 6). Đây là giới hạn của nguồn dữ liệu. Mô hình cal-far chỉ hơn khí hậu rất ít, nên web nói rõ là khó đoán trước.");
}
{
  const s = content("Kiểm chứng: tính lại độc lập, so từng khóa");
  table(s, [
    ["Script", "So cái gì với cái gì", "Kết quả"],
    ["verify_streaming_vs_gold", "Streaming với batch DuckDB, từng khóa", "13 / 13"],
    ["verify_serving", "Dự báo, điểm, kỹ năng với NumPy (|Δp| ≤ 2,2e-16)", "10 / 10"],
    ["verify_gold", "Batch với JSON thô; rò rỉ; trùng khóa", "49 / 49"],
    ["verify_postgres", "Delta với Postgres; quyền chỉ đọc", "43 / 43"],
    ["verify_model_versions", "Bản song song, 10/25 mm, hạn 6–7", "9 / 9"],
    ["verify_qc · verify_alerts", "Cờ QC, cảnh báo mưa lớn với SQL độc lập", "8 / 8 · 5 / 5"],
    ["Playwright (web)", "7 trang × 2 ngôn ngữ, admin, RSS", "26 / 26"],
  ], M, TOP, 8.4, [2.9, 4.1, 1.4], { mono: 0, boldCol: 2, align: ["left", "left", "center"], colColor: (i, j) => j === 2 ? S.pri : null, size: 14 });
  card(s, M + 8.7, TOP, CW - 8.7, 2.6, "Vì sao phải độc lập", "Nếu script kiểm dùng chung mã với phần được kiểm, một lỗi chung xuất hiện ở cả hai phía và phép so vẫn PASS.", { bodySize: 15 });
  stat(s, M + 8.7, TOP + 2.85, CW - 8.7, "73 613", "khóa giờ bị nhân đôi do tệp thừa — verify_gold đã bắt được", C.accent3);
  note(s, M, 6.15, CW, 0.7, "Giới hạn: chứng minh streaming khớp batch trên các khoảng ngày đã chạy; không phủ mọi thứ tự đến. Phần đó do Mệnh đề 1 đảm nhận.");
  s.addNotes("Mỗi phần có script tính lại bằng DuckDB hoặc NumPy, không qua Spark. Streaming trùng batch tới 0 sai lệch.");
}

// =====================================================================
sec("4. Mô hình và kết quả", "Hiệu chỉnh đơn giản, đánh giá ngoài mẫu và trực tuyến");
{
  const s = content("Mô hình cal-v1-pooled: logistic cho ba ngưỡng");
  s.addText("P(R ≥ τ | x) = σ(β₀ + βᵀx),   τ ∈ {1, 10, 25} mm", { x: M, y: TOP, w: CW, h: 0.65, fontSize: 24, color: C.text2, fontFace: THEME.headFontFace, isTextBox: true, margin: 0 });
  const cw = (CW - 0.6) / 3;
  card(s, M, TOP + 0.95, cw, 2.75, "14 đặc trưng", "log(1 + dự báo) của 5 mô hình; sin/cos tháng; mưa đã đo 24/72/168 giờ; cờ thiếu; hạn 1–5.");
  card(s, M + cw + 0.3, TOP + 0.95, cw, 2.75, "Lượng mưa", "OLS trên log(1 + R): trung vị cho MAE, kỳ vọng (hệ số smearing Duan) cho RMSE.");
  card(s, M + 2 * (cw + 0.3), TOP + 0.95, cw, 2.75, "Phục vụ", "Lưu JSON, Spark áp bằng SQL. CURRENT hiện cho người xem; SHADOW chạy song song, chấm điểm như nhau.");
  table(s, [["Tập", "Thời gian (ngày mục tiêu)", "Số mẫu"], ["Huấn luyện", "26/01/2024 – 30/09/2025", "177 745"], ["Kiểm định", "01/10/2025 – 21/11/2026 (91 trạm)", "139 280"]],
    M, 4.55, CW, [2.5, 6.6, CW - 9.1], { align: ["left", "left", "right"], size: 15 });
  note(s, M, 6.25, CW, 0.6, "Chia theo thời gian, không xáo trộn. Tham chiếu BSS: khí hậu dài hạn 2016–2025 của từng trạm.");
  s.addNotes("Mô hình cố ý đơn giản. Phần thí nghiệm cho thấy mô hình phức tạp hơn không thắng với khoảng 20 tháng dữ liệu.");
}
{
  const s = content("Dự báo thô kém hơn khí hậu; hiệu chỉnh vượt lên");
  s.addChart(pres.charts.BAR, [{ name: "BSS", labels: ["AIFS", "IFS", "JMA", "GFS", "GEM", "Persistence", "Tỷ lệ mô hình", "Khí hậu", "cal-v1-pooled"],
    values: [-1.315, -1.222, -1.062, -0.949, -0.742, -0.845, -0.585, 0, 0.180] }], {
    x: M, y: TOP, w: 8.0, h: 5.35, barDir: "bar", showValue: true, dataLabelFormatCode: "0.00", dataLabelPosition: "outEnd",
    chartColors: [HEX.accent3], invertedColors: [HEX.accent3], showLegend: false, showTitle: true, title: "BSS ≥ 1 mm, hạn 1–5 (139 280 mẫu kiểm định)",
    valAxisMinVal: -1.6, valAxisMaxVal: 0.4, valAxisMajorUnit: 0.4, ...AX, catAxisLabelPos: "low",
  });
  const x2 = M + 8.3, w2 = W - M - x2;
  stat(s, x2, TOP, w2, "0,180", "BSS của mô hình hiệu chỉnh; dương ở mọi hạn và mọi mùa");
  stat(s, x2, TOP + 1.9, w2, "1,7–2,3×", "Brier của dự báo thô so với khí hậu", C.accent3);
  stat(s, x2, TOP + 3.8, w2, "6,6 → 5,6", "MAE (mm/ngày): mô hình thô tốt nhất → hiệu chỉnh");
  s.addNotes("Bằng chứng cho L1: năm mô hình thô có BSS từ −0,74 đến −1,32. Sau hiệu chỉnh BSS 0,180. Thanh màu đỏ là dưới mức khí hậu.");
}
{
  const s = content("Thông tin nằm ở mức đồng thuận của các mô hình");
  s.addChart(pres.charts.BAR, [{ name: "ROC AUC", labels: ["Persistence", "Trung bình 5 mô hình", "Khí hậu", "GEM (tốt nhất)", "Tỷ lệ mô hình ≥ 1 mm", "cal-v1-pooled"], values: [0.531, 0.595, 0.596, 0.625, 0.700, 0.759] }], {
    x: M, y: TOP, w: 7.2, h: 4.4, barDir: "bar", showValue: true, dataLabelFormatCode: "0.000", dataLabelPosition: "outEnd",
    chartColors: [S.pri], showLegend: false, showTitle: true, title: "ROC AUC (0,5 = đoán ngẫu nhiên)", valAxisMinVal: 0.5, valAxisMaxVal: 0.8, valAxisMajorUnit: 0.1, ...AX, catAxisLabelPos: "low",
  });
  const x2 = M + 7.5, w2 = W - M - x2;
  card(s, x2, TOP, w2, 2.0, "Hai lỗi khác nhau", "BSS âm sâu là lỗi hiệu chuẩn (báo mưa quá nhiều). AUC thấp là lỗi phân biệt (chung ô lưới).", { bodySize: 15 });
  stat(s, x2, TOP + 2.3, (w2 - 0.3) / 2, "0,179", "BSS chỉ với trung bình mô hình");
  stat(s, x2 + (w2 - 0.3) / 2 + 0.3, TOP + 2.3, (w2 - 0.3) / 2, "0,180", "BSS mô hình đủ 14 đặc trưng");
  decision(s, M, 6.0, CW, 0.85, "Giữ mô hình tuyến tính: gần như toàn bộ kỹ năng đến từ hiệu chuẩn tín hiệu đồng thuận; tháng và mưa đã đo thêm rất ít.", "+0,001");
  s.addNotes("Tỷ lệ mô hình báo mưa có AUC 0,70 nhưng BSS âm vì chưa hiệu chuẩn. Logistic chỉ trên trung bình mô hình đạt 0,179, gần bằng mô hình đầy đủ 0,180.");
}
{
  const s = content("Kỹ năng giảm theo hạn, gần bằng 0 ở giữa mùa 1");
  const cw = (CW - 0.4) / 2;
  s.addChart(pres.charts.BAR, [{ name: "BSS", labels: ["Hạn 1", "Hạn 2", "Hạn 3", "Hạn 4", "Hạn 5"], values: [0.212, 0.203, 0.180, 0.160, 0.146] }], {
    x: M, y: TOP, w: cw, h: 4.4, barDir: "col", showValue: true, dataLabelFormatCode: "0.000", dataLabelPosition: "outEnd",
    chartColors: [S.pri], showLegend: false, showTitle: true, title: "BSS theo hạn (ngày)", valAxisMinVal: 0, valAxisMaxVal: 0.3, valAxisMajorUnit: 0.1, ...AX,
  });
  s.addChart(pres.charts.BAR, [{ name: "BSS", labels: ["Đông Bắc 12–3", "Giữa mùa 4–5", "Tây Nam 6–9", "Giữa mùa 10–11"], values: [0.274, 0.029, 0.200, 0.149] }], {
    x: M + cw + 0.4, y: TOP, w: cw, h: 4.4, barDir: "col", showValue: true, dataLabelFormatCode: "0.000", dataLabelPosition: "outEnd",
    chartColors: [S.pri], showLegend: false, showTitle: true, title: "BSS theo mùa gió", valAxisMinVal: 0, valAxisMaxVal: 0.3, valAxisMajorUnit: 0.1, ...AX,
  });
  card(s, M, 6.05, CW, 0.8, "Tháng 4–5: mưa dông đối lưu buổi chiều", "— loại mưa mà mô hình 9–25 km không phân giải được; mô hình thô ở mùa này có AUC chỉ ~0,53.", { headSize: 16, bodySize: 15, valign: "middle" });
  s.addNotes("Kỹ năng giảm đều theo hạn. Theo mùa, Đông Bắc cao nhất, giữa mùa 1 gần như không có kỹ năng. Mỗi mùa chỉ có một năm kiểm định nên so sánh giữa mùa mang tính tham khảo.");
}
{
  const s = content("Hiệu chuẩn tốt ngoài mẫu: báo 60 % thì mưa ~60 %");
  const ih = 5.4, iw = ih * 780 / 975;
  s.addImage({ path: path.join(IMG, "reliability_lead1-5.png"), x: M, y: TOP - 0.05, w: iw, h: ih, altText: "Biểu đồ reliability hạn 1–5 trên tập kiểm định" });
  const x2 = M + iw + 0.4, w2 = W - M - x2;
  card(s, x2, TOP, w2, 2.1, "Cách đọc", "Mỗi điểm: các lần báo cùng một mức xác suất. Càng gần đường chéo, xác suất càng đáng tin.", { bodySize: 16 });
  card(s, x2, TOP + 2.35, w2, 2.1, "Vì sao đáng chú ý", "Logistic chỉ hiệu chuẩn trên tập huấn luyện. Bám đường chéo trên tập kiểm định nghĩa là phân phối không trôi mạnh giữa hai giai đoạn.", { bodySize: 16 });
  note(s, x2, TOP + 4.7, w2, 0.8, "Điều kiện này không còn đúng ở cuối 11/2026 — xem slide sau.");
  s.addNotes("Biểu đồ reliability của mô hình trên tập kiểm định. Mô hình thô thì nằm xa đường chéo.");
}
{
  const s = content("Kỹ năng trực tuyến thấp hơn offline và đang giảm");
  s.addChart(pres.charts.LINE, [
    { name: "Offline (kiểm định)", labels: ["1", "2", "3", "4", "5"], values: [0.212, 0.203, 0.180, 0.160, 0.146] },
    { name: "Trực tuyến 25/10–24/11", labels: ["1", "2", "3", "4", "5"], values: [0.177, 0.186, 0.111, 0.133, 0.110] },
    { name: "Trực tuyến 25/11–08/12", labels: ["1", "2", "3", "4", "5"], values: [0.058, 0.085, 0.027, -0.022, -0.068] },
  ], {
    x: M, y: TOP, w: 7.9, h: 4.35, chartColors: [HEX.accent4, S.pri, HEX.accent3], lineSize: 3, lineDataSymbolSize: 8,
    showLegend: true, legendPos: "b", legendFontSize: 13, legendColor: HEX.dk1, showTitle: true, title: "BSS ≥ 1 mm theo hạn (ngày)",
    valAxisMinVal: -0.1, valAxisMaxVal: 0.25, valAxisMajorUnit: 0.05, valAxisLabelFormatCode: "0.00", ...AX,
  });
  const x2 = M + 8.2, w2 = W - M - x2;
  stat(s, x2, TOP, w2, "57,7 %", "xác suất trung bình đã báo từ 25/11 …", C.accent3);
  stat(s, x2, TOP + 1.9, w2, "48,7 %", "… tần suất mưa thật cùng giai đoạn", C.text2);
  decision(s, M, 6.0, CW, 0.85, "Không vá bằng hiệu chỉnh lại; theo dõi bằng web.model_health (ECE 30 ngày > 0,05) và huấn luyện lại. Nguyên nhân chưa xác định.", "+9 điểm %");
  s.addNotes("Dự báo đã công bố được chấm khi có số đo. Tháng đầu gần offline; từ 25/11 hạn 4–5 âm vì báo mưa nhiều hơn thực tế 9 điểm phần trăm. Giả thuyết tháng 11–12 khô bất thường chưa được kiểm; 14 ngày là quá ít.");
}
{
  const s = content("Trực tuyến vẫn vượt xa mô hình thô và bản tin NEA");
  s.addChart(pres.charts.BAR, [
    { name: "Hiệu chỉnh (trực tuyến)", labels: ["Hạn 1", "Hạn 4"], values: [0.24, 0.15] },
    { name: "Bản tin NEA (0/1 tại trạm)", labels: ["Hạn 1", "Hạn 4"], values: [-0.66, -1.14] },
    { name: "Mô hình thô", labels: ["Hạn 1", "Hạn 4"], values: [-0.73, -0.68] },
  ], {
    x: M, y: TOP, w: 7.4, h: 5.3, barDir: "col", barGrouping: "clustered", showValue: true, dataLabelFormatCode: "0.00", dataLabelPosition: "outEnd",
    chartColors: [S.pri, HEX.accent2, HEX.accent3], showLegend: true, legendPos: "b", legendFontSize: 13, legendColor: HEX.dk1,
    showTitle: true, title: "BSS ≥ 1 mm — NEA và hiệu chỉnh: 26/8–22/11 cùng khóa; mô hình thô: 25/10–08/12", valAxisMinVal: -1.4, valAxisMaxVal: 0.4, ...AX,
  });
  const x2 = M + 7.7, w2 = W - M - x2;
  card(s, x2, TOP, w2, 2.4, "Đọc đúng con số NEA", "NEA dự báo cho cả vùng (“có thể mưa dông ở đâu đó”). Quy về một trạm thì báo mưa quá nhiều: khác mục đích, không phải NEA kém.", { bodySize: 15 });
  table(s, [["Web dùng", "Hạn 1", "Hạn 2", "Hạn 4"], ["parity", "0,163", "0,164", "0,106"], ["latest", "0,177", "0,186", "0,133"]],
    x2, TOP + 2.65, w2, [1.5, (w2 - 1.5) / 3, (w2 - 1.5) / 3, (w2 - 1.5) / 3], { align: ["left", "right", "right", "right"], size: 14, rowFill: (i) => i === 2 ? "DCEFF2" : null });
  decision(s, x2, TOP + 4.45, w2, 0.85, "Web dùng latest: tốt hơn ở 4/6 hạn.", "4/6");
  s.addNotes("NEA: giai đoạn 26/8–22/11, cùng khóa với mô hình hiệu chỉnh. latest dùng lần chạy mới nhất; parity chỉ dùng phần Previous Runs cũng có. Lợi thế dữ liệu mới hơn lớn hơn thiệt hại do lệch phân phối.");
}
{
  const s = content("Thí nghiệm: phần lớn âm tính, và điều đó có ích");
  table(s, [
    ["Thí nghiệm", "Kết quả so với bản chính", "Quyết định"],
    ["Đặc trưng đồng thuận", "ΔBSS +0,004, KTC 95 % [−0,002; +0,010]", "Không"],
    ["Thêm khí hậu làm đặc trưng", "BSS giảm 0,014 (1 mm), 0,025 (25 mm)", "Không"],
    ["HistGradientBoosting", "BSS 0,141 so với 0,180", "Không"],
    ["Analog bằng LSH", "BSS 0,093; LSH trùng 91 % với kNN chính xác", "Không"],
    ["Hiệu chỉnh Platt theo mùa", "Không hơn Platt chung; 10 mm kém đi", "Không"],
    ["Huấn luyện lại tới 10/2026", "Hơn bản cũ ở cả 5 hạn (hạn 2: 0,151 so với 0,127)", "Đổi CURRENT"],
    ["Dự báo theo vùng", "BSS so với khí hậu vùng +0,29 / +0,23 / +0,11", "Triển khai"],
  ], M, TOP, CW, [3.6, 6.3, CW - 9.9], { boldCol: 2, size: 15, colColor: (i, j, c) => j === 2 ? (c === "Không" ? HEX.accent4 : S.pri) : null });
  decision(s, M, 6.0, CW, 0.85, "Chỉ triển khai khi khoảng tin cậy (bootstrap theo khối) không chứa 0. Tín hiệu chính chỉ một chiều, dữ liệu ~20 tháng: mô hình linh hoạt hơn học thêm nhiễu.", "KTC ∌ 0");
  s.addNotes("Với analog, nhóm loại trừ khả năng lỗi do LSH: tập láng giềng trùng 91–93% với kNN chính xác mà vẫn kém. Nút thắt là thư viện quá nhỏ.");
}
{
  const s = content("Biến NWP mới: có ý nghĩa ở 1 mm, chưa đủ ở 25 mm");
  // khoảng tin cậy vẽ tay: trục ΔBSS từ −0,01 đến +0,07
  const x0 = M + 2.6, x1 = M + 8.4, lo = -0.01, hi = 0.07, X = (v) => x0 + (v - lo) / (hi - lo) * (x1 - x0);
  const rows = [["≥ 1 mm · dev", 0.017, 0.002, 0.032], ["≥ 1 mm · holdout", 0.038, 0.014, 0.065], ["≥ 10 mm · dev", 0.006, null, null],
    ["≥ 10 mm · holdout", 0.018, 0.002, 0.038], ["≥ 25 mm · dev", 0.003, null, null], ["≥ 25 mm · holdout", 0.004, null, null]];
  const yA = TOP + 0.35;
  s.addShape(pres.shapes.LINE, { x: X(0), y: yA - 0.2, w: 0, h: rows.length * 0.62 + 0.2, line: { color: C.accent3, width: 1.5, dashType: "dash" }, objectName: "duong 0" });
  rows.forEach((r, i) => {
    const y = yA + i * 0.62 + 0.25, known = r[2] !== null, sig = known && r[2] > 0;
    s.addText(r[0], { x: M, y: y - 0.22, w: 2.45, h: 0.44, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "middle" });
    if (known) s.addShape(pres.shapes.LINE, { x: X(r[2]), y, w: X(r[3]) - X(r[2]), h: 0, line: { color: S.pri, width: 4 }, objectName: "ktc " + r[0] });
    s.addShape(pres.shapes.OVAL, { x: X(r[1]) - 0.11, y: y - 0.11, w: 0.22, h: 0.22, fill: { color: sig ? C.text2 : C.accent4 }, line: { type: "none" }, objectName: "diem " + r[0] });
    const lab = (r[1] >= 0 ? "+" : "") + r[1].toFixed(3).replace(".", ",") + (known ? "" : "  (KTC chứa 0)");
    s.addText(lab, { x: (known ? X(r[3]) : X(r[1])) + 0.2, y: y - 0.2, w: 2.2, h: 0.4, fontSize: 13, color: known ? C.text1 : C.accent4, isTextBox: true, margin: 0, valign: "middle" });
  });
  const yAx = yA + rows.length * 0.62 + 0.15;
  [-0.01, 0, 0.02, 0.04, 0.06].forEach((v) => s.addText(v.toFixed(2).replace(".", ","), { x: X(v) - 0.4, y: yAx, w: 0.8, h: 0.3, fontSize: 11, color: C.accent4, align: "center", isTextBox: true, margin: 0 }));
  s.addText("ΔBSS và KTC 95 % (bootstrap theo tuần, 1 000 lần)", { x: x0, y: yAx + 0.3, w: x1 - x0, h: 0.3, fontSize: 12, color: C.accent4, align: "center", isTextBox: true, margin: 0 });
  const x2 = M + 9.6, w2 = W - M - x2;
  card(s, x2, TOP, w2, 2.4, "Biến thêm", "Độ ẩm, điểm sương, lượng mây, áp suất (5 mô hình); CAPE (GFS, GEM).", { bodySize: 15, icon: false });
  card(s, x2, TOP + 2.6, w2, 1.75, "Giao thức", "Cố định trước khi xem kết quả; holdout ≥ 04/2026 chỉ chạy một lần.", { bodySize: 15, icon: false });
  decision(s, M, 6.0, CW, 0.85, "Chưa đổi bản chính. Tải đủ 24 ô lưới, thêm vào luồng live, chạy SHADOW ≥ 3 tuần. 1 mm vẫn có ý nghĩa sau hiệu chỉnh Bonferroni.", "+0,038");
  s.addNotes("Thanh màu xanh là khoảng tin cậy không chứa 0. Ở 1 mm có ý nghĩa trên cả dev và holdout; 10 mm chỉ có ở holdout; 25 mm không có bằng chứng. Thí nghiệm mới dùng một ô lưới mỗi mô hình.");
}

// =====================================================================
sec("5. Vận hành và web", "Chạy liên tục trên một server Linux 5,8 GB dùng chung");
{
  const s = content("Số đo vận hành trên server (23/11 – 09/12/2026)");
  const cw = (CW - 0.9) / 4;
  stat(s, M, TOP, cw, "99,9 %", "1 392 / 1 393 chu kỳ ok; 14 ngày gần nhất 1 253 / 1 253");
  stat(s, M + (cw + 0.3), TOP, cw, "191 s", "trung vị một chu kỳ; p95 278 s");
  stat(s, M + 2 * (cw + 0.3), TOP, cw, "365 MB", "RAM thường trực lúc rảnh; web thêm ~80 MB");
  stat(s, M + 3 * (cw + 0.3), TOP, cw, "≤ 95 s", "từ lúc NEA công bố đến Delta (chế độ thường trực)");
  s.addChart(pres.charts.BAR, [{ name: "RAM (MB)", labels: ["Kafka", "rf-alert", "Producer NEA", "Web", "Spark (rảnh)"], values: [270, 58, 37, 80, 0] }], {
    x: M, y: 3.65, w: 6.6, h: 3.2, barDir: "bar", showValue: true, dataLabelPosition: "outEnd", chartColors: [S.pri],
    showLegend: false, showTitle: true, title: "RAM lúc rảnh theo dịch vụ (MB)", valAxisMinVal: 0, valAxisMaxVal: 320, valAxisHidden: true, ...AX, catAxisLabelPos: "low",
  });
  card(s, M + 6.9, 3.7, CW - 6.9, 3.1, "Độ trễ: hai con số, hai chế độ", "Thường trực: NEA công bố → Delta ≤ 95 s; từ event time trung vị 421 s vì riêng NEA đã mất 386–446 s. Chu kỳ: thêm tối đa 15 phút cho dự báo; mưa hiện tại vẫn 30 s.", { bodySize: 15 });
  s.addNotes("Server chỉ giữ dữ liệu và mô hình; mã được đóng thành image từ máy phát triển. Phần lớn độ trễ đầu-cuối nằm ở phía NEA chứ không ở pipeline.");
}
{
  const s = content("Tự phục hồi sau hai sự cố thật");
  const cw = (CW - 0.3) / 2;
  card(s, M, TOP, cw, 2.6, "23/11 · mất mạng nhiều giờ", "Cron chạy tiếp từ checkpoint khi có mạng lại. Kafka giữ bản ghi 7 ngày nên không mất quan trắc đã nhận.", { bodySize: 16 });
  card(s, M + cw + 0.3, TOP, cw, 2.6, "26–27/11 · treo cứng 22 giờ", "Sau sự cố, thêm watchdog phần cứng và cron @reboot tự nạp bù khoảng mất.", { bodySize: 16, fill: "FBEAE6" });
  flow(s, [["Máy khởi động lại", "watchdog hoặc lịch 04:00 / 16:00"], ["recover_gap", "tải lại mưa NEA của khoảng mất"], ["Replay", "vào cùng topic Kafka"], ["Chu kỳ kế tiếp", "MERGE như dữ liệu đến muộn", "DCEFF2"]], 4.35, 1.45, { headSize: 16, bodySize: 14 });
  decision(s, M, 6.0, CW, 0.85, "Nạp bù chỉ là một lần phát lại — đúng nhờ Mệnh đề 1. Ngày 26/11 đủ 24 giờ, 86/88 trạm có nhãn hợp lệ.", "86 / 88");
  s.addNotes("Bản tin NEA trong lúc dừng không lấy lại được vì API không lưu lịch sử — đó là giới hạn còn lại.");
}
{
  const s = content("Rainline: dự báo và độ tin cậy công khai");
  const ih = 3.75, iw = ih * 1920 / 1350;
  s.addImage({ path: path.join(IMG, "web_forecast.png"), x: M, y: TOP, w: iw, h: ih, altText: "Trang Dự báo: dải 7 ngày và bản đồ xác suất theo trạm" });
  s.addImage({ path: path.join(IMG, "web_accuracy.png"), x: W - M - iw, y: TOP, w: iw, h: ih, altText: "Trang Độ tin cậy: reliability so với NEA và ECMWF thô" });
  s.addText("Dải 7 ngày, bảng vùng × ngày, bản đồ theo trạm; hạn 6–7 ghi “độ tin cậy thấp”", { x: M, y: TOP + ih + 0.12, w: iw, h: 0.6, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "top" });
  s.addText("Kỹ năng thật của dự báo đã phát hành, cạnh NEA và mô hình thô", { x: W - M - iw, y: TOP + ih + 0.12, w: iw, h: 0.6, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "top" });
  decision(s, M, 6.0, CW, 0.85, "Nói xác suất bằng lời (< 20 % ít khả năng … ≥ 70 % gần như chắc chắn) và công bố kỹ năng thật để người xem tự kiểm L1, L5.", "4 mức");
  s.addNotes("Demo trực tiếp nếu có thời gian: quantumenia.taila0fc26.ts.net:10000. Web chỉ đọc Postgres bằng role chỉ đọc.");
}

// =====================================================================
sec("6. Kết luận", "Đã chứng minh đến đâu, học được gì, làm gì tiếp");
{
  const s = content("Sáu luận điểm: đã chứng minh đến đâu");
  table(s, [
    ["", "Kết luận", "Căn cứ và giới hạn"],
    ["L1", "Đúng, offline lẫn trực tuyến", "BSS thô −0,74 đến −1,32; trực tuyến −0,68 đến −0,76"],
    ["L2", "Đúng với (A1), (A2)", "Mệnh đề 1; lỗi tìm ra khi chứng minh đã sửa và kiểm"],
    ["L3", "Đúng với (B1)–(B3)", "Mệnh đề 2; 0 vi phạm. B1, B3 kiểm trên dữ liệu hiện nay"],
    ["L4", "Đúng trên khoảng đã kiểm", "13/13 và 10/10 PASS; sai số 0 hoặc ≤ 2,2e-16"],
    ["L5", "Đúng offline; trực tuyến yếu hơn", "0,180 offline; âm ở hạn 4–5 từ 25/11 do lệch hiệu chuẩn"],
    ["L6", "Đúng trong 17 ngày đo", "1 392 / 1 393 chu kỳ ok; tự phục hồi qua 2 sự cố"],
  ], M, TOP, CW, [0.8, 4.0, CW - 4.8], { boldCol: 0, size: 15, rowH: 0.6, colColor: (i, j) => j === 0 ? S.pri : null, rowFill: (i) => i === 5 ? "FDF0DB" : null });
  s.addNotes("Mỗi luận điểm được nêu cùng điều kiện của nó. L5 là chỗ yếu nhất và được nói thẳng.");
}
{
  const s = content("Bài học, hạn chế và hướng tiếp theo");
  const cw = (CW - 0.6) / 3;
  card(s, M, TOP, cw, 5.3, "Bài học", "• Tính đúng không nên phụ thuộc thứ tự dữ liệu đến\n• Chống rò rỉ quan trọng ngang chọn thuật toán\n• Kiểm chứng phải độc lập với thứ được kiểm\n• Chứng minh bắt được lỗi kiểm thử bỏ sót\n• Dữ liệu ít: mô hình đơn giản thắng", { bodySize: 16, headSize: 22 });
  card(s, M + cw + 0.3, TOP, cw, 5.3, "Hạn chế", "• Kỹ năng trực tuyến giảm từ cuối 11/2026\n• Chưa có KTC cho BSS gộp; mỗi mùa một năm\n• Hạn 6–7 và ngưỡng 25 mm gần như không có kỹ năng tại trạm\n• Một server duy nhất", { bodySize: 16, headSize: 22, fill: "FBEAE6" });
  card(s, M + 2 * (cw + 0.3), TOP, cw, 5.3, "Tiếp theo", "• cal-v2 với biến NWP mới, chạy SHADOW ≥ 3 tuần\n• KTC cho kỹ năng trực tuyến trên web\n• Huấn luyện lại định kỳ\n• Dự báo 0–6 giờ từ trạm lân cận\n• Spark sang cụm chỉ bằng --master", { bodySize: 16, headSize: 22, fill: "E8F6EC" });
  s.addNotes("Tiêu chí đổi bản chính cho cal-v2: BSS trực tuyến tốt hơn ở ít nhất 2/3 ngưỡng của hạn 1–5 và không kém hơn ở hạn 6–7.");
}
{
  const s = pres.addSlide({ masterName: "Toi", sectionTitle: section }); n++;
  cover(s, "end");
  s.addText(CREDITS.join("  ·  "), { x: M, y: 6.75, w: CW, h: 0.5, fontSize: 10, color: "CFE3E8", isTextBox: true, margin: 0, valign: "bottom" });
  s.addText("Cảm ơn đã lắng nghe", { placeholder: "title" });
  s.addText([
    { text: "Rainline — mưa Singapore, nói bằng xác suất", options: { breakLine: true } },
    { text: "quantumenia.taila0fc26.ts.net:10000", options: { color: C.accent2, bold: true, breakLine: true } },
    { text: "Câu hỏi và thảo luận", options: {} },
  ], { placeholder: "body" });
  s.addNotes("Mời đặt câu hỏi.");
}

}
(async () => {
  await prepIcons(ALL_ICONS, ["FFFFFF"]);
  buildAll();
  const file = path.join(OUT, process.env.DECK_NAME || "rainline_slides.pptx");
  await pres.writeFile({ fileName: file });
  await applyTheme(file, THEME);
  console.log("wrote", file, n, "slides");
})();
