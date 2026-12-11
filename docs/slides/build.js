// Dựng slide thuyết trình Rainline từ báo cáo (docs/report_overleaf). Chạy: node build.js <thư mục ra> <thư mục ảnh báo cáo>
const pptxgen = require("pptxgenjs");
const path = require("path");
const { applyTheme } = require(process.env.SKILL_DIR + "/scripts/apply_theme.js");

const OUT = process.argv[2];
const IMG = process.argv[3];
const ARCH = path.join(__dirname, "arch.png");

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

const W = 13.333, M = 0.6;

// ---------- layout ----------
pres.defineSlideMaster({
  title: "Tieu de toi",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M, y: 2.0, w: W - 2 * M, h: 1.9, fontSize: 40, bold: true, color: C.background1, valign: "bottom", align: "left", fontFace: THEME.headFontFace }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: M, y: 4.1, w: W - 2 * M, h: 2.4, fontSize: 18, color: C.accent5, valign: "top" }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "Noi dung",
  background: { color: C.background1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M, y: 0.35, w: W - 2 * M, h: 0.95, fontSize: 32, bold: true, color: C.text2, valign: "middle", fontFace: THEME.headFontFace }, text: "" } },
    { text: { text: "CO3137 · Dữ liệu lớn · Rainline", options: { x: M, y: 7.0, w: 6, h: 0.3, fontSize: 10, color: C.accent4, margin: 0 } } },
  ],
  slideNumber: { x: W - M - 0.6, y: 7.0, w: 0.6, h: 0.3, fontSize: 10, color: C.accent4, align: "right" },
});

let n = 0;
function content(section, title) {
  const s = pres.addSlide({ masterName: "Noi dung", sectionTitle: section });
  s.addText(title, { placeholder: "title" });
  n++;
  return s;
}

// ---------- thành phần ----------
function card(s, x, y, w, h, head, body, opt = {}) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, {
    x, y, w, h, rectRadius: 0.08, fill: { color: opt.fill || C.background2 }, line: { type: "none" },
    objectName: "card " + head,
  });
  const runs = [];
  if (opt.tag) runs.push({ text: opt.tag + "  ", options: { bold: true, color: opt.tagColor || C.accent1, fontSize: opt.headSize || 20 } });
  runs.push({ text: head, options: { bold: true, color: C.text2, fontSize: opt.headSize || 20, breakLine: true } });
  runs.push({ text: body, options: { color: C.text1, fontSize: opt.bodySize || 17 } });
  s.addText(runs, { x: x + 0.2, y: y + 0.15, w: w - 0.4, h: h - 0.3, valign: "top", isTextBox: true, paraSpaceAfter: 4, margin: 0 });
}
function stat(s, x, y, w, big, label, color) {
  s.addText(big, { x, y, w, h: 0.95, fontSize: 48, bold: true, color: color || C.accent1, fontFace: THEME.headFontFace, isTextBox: true, margin: 0, valign: "bottom" });
  s.addText(label, { x, y: y + 1.0, w, h: 0.75, fontSize: 14, color: C.text1, isTextBox: true, margin: 0, valign: "top" });
}
function bullets(s, items, x, y, w, h, size = 16) {
  s.addText(items.map((t, i) => {
    if (Array.isArray(t)) return { text: t[0], options: { bullet: true, breakLine: i < items.length - 1, runs: undefined } };
    return { text: t, options: { bullet: true, breakLine: i < items.length - 1 } };
  }), { x, y, w, h, fontSize: size, color: C.text1, paraSpaceAfter: 8, valign: "top", isTextBox: true, margin: 0 });
}
function note(s, x, y, w, h, text, color) {
  s.addText(text, { x, y, w, h, fontSize: 14, italic: true, color: color || C.accent4, isTextBox: true, margin: 0, valign: "top" });
}
const AX = { catAxisLabelColor: HEX.dk1, valAxisLabelColor: HEX.accent4, catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt",
  dataLabelFontFace: "+mn-lt", titleFontFace: "+mn-lt", legendFontFace: "+mn-lt", catAxisLabelFontSize: 12, valAxisLabelFontSize: 11,
  dataLabelFontSize: 11, valGridLine: { color: "D6E3E6", size: 0.5 }, catGridLine: { style: "none" }, titleColor: HEX.dk2, titleFontSize: 14 };

// =====================================================================
// 1. Tiêu đề
pres.addSection({ title: "Mở đầu" });
{
  const s = pres.addSlide({ masterName: "Tieu de toi", sectionTitle: "Mở đầu" }); n++;
  s.addText("Hiệu chỉnh dự báo mưa theo trạm bằng kiến trúc xử lý dòng", { placeholder: "title" });
  s.addText([
    { text: "Rainline · Báo cáo bài tập lớn môn Dữ liệu lớn (CO3137), lớp L01", options: { breakLine: true } },
    { text: "GVHD: Nguyễn Quang Hùng", options: { breakLine: true } },
    { text: "Trần Gia Bảo Anh · Nguyễn Tiến Bách · Đặng Thanh Vũ · Phan Thanh Tấn", options: {} },
  ], { placeholder: "body" });
  s.addNotes("Giới thiệu nhóm và đề tài: dự báo xác suất mưa cho từng trạm đo ở Singapore, hạn 1–7 ngày, chạy trên một pipeline xử lý dòng. Trang web đang chạy thật ở quantumenia.taila0fc26.ts.net:10000.");
}

// 2. Vấn đề
{
  const s = content("Mở đầu", "Mô hình thời tiết toàn cầu quá thô cho từng trạm");
  stat(s, M, 1.7, 3.6, "9–25 km", "độ phân giải của 5 mô hình NWP; cả Singapore chỉ rộng ~50 × 27 km");
  stat(s, M + 4.15, 1.7, 3.6, "64 / 89", "trạm nhận cùng một giá trị dự báo từ một ô lưới ECMWF IFS");
  stat(s, M + 8.3, 1.7, 3.6, "56–88 %", "số ngày mô hình báo “có mưa ≥ 1 mm”, trong khi thực tế chỉ 35 %", C.accent3);
  card(s, M, 4.3, W - 2 * M, 2.2, "Câu hỏi của đề tài",
    "Tại 08:00 mỗi ngày, với mỗi trạm và hạn 1–7 ngày: xác suất mưa ≥ 1 / 10 / 25 mm là bao nhiêu, chỉ dùng thông tin đã thực sự có tại thời điểm đó? " +
    "Dữ liệu: quan trắc mưa 5 phút của NEA (~90 trạm, từ 2016) và dự báo quá khứ của 5 mô hình qua Open-Meteo (từ 2024).");
  s.addNotes("Mô hình toàn cầu có ô lưới 9–25 km, nên 64 trên 89 trạm dùng chung một giá trị IFS. Mô hình báo mưa ở 56–88% số ngày trong khi thực tế 35%. Bài toán: hiệu chỉnh thống kê (MOS) từng trạm, không được nhìn trước tương lai.");
}

// 3. Sáu luận điểm
{
  const s = content("Mở đầu", "Sáu luận điểm báo cáo bảo vệ");
  const L = [
    ["L1", "Dự báo thô không dùng trực tiếp được", "BSS âm ở cả 5 mô hình (đo)"],
    ["L2", "Kết quả không phụ thuộc thứ tự đến", "Mệnh đề 1 + kiểm chứng"],
    ["L3", "Không rò rỉ thông tin tương lai", "Mệnh đề 2 + verify_gold"],
    ["L4", "Streaming khớp batch từng khóa", "13/13 và 10/10 PASS"],
    ["L5", "Hiệu chỉnh có kỹ năng, kèm giới hạn", "Offline 0,180; trực tuyến thấp hơn"],
    ["L6", "Chạy liên tục trên máy 5,8 GB", "1 392/1 393 chu kỳ ok"],
  ];
  const cw = (W - 2 * M - 2 * 0.3) / 3, ch = 2.35;
  L.forEach((l, i) => {
    const x = M + (i % 3) * (cw + 0.3), y = 1.6 + Math.floor(i / 3) * (ch + 0.3);
    card(s, x, y, cw, ch, l[1], l[2], { tag: l[0], tagColor: i === 4 ? C.accent2 : C.accent1 });
  });
  s.addNotes("Toàn bộ bài trình bày đi theo sáu luận điểm. Mỗi luận điểm có một loại bằng chứng: lập luận (mệnh đề có chứng minh), kiểm chứng tự động, hoặc số đo. L5 được nêu kèm giới hạn: kỹ năng trực tuyến thấp hơn offline.");
}

// 4. Dữ liệu
pres.addSection({ title: "Dữ liệu và kiến trúc" });
{
  const s = content("Dữ liệu và kiến trúc", "Bốn chữ V đều đo được trên dữ liệu thật");
  const items = [
    ["Velocity", "Mưa 5 phút đến theo hai đợt (sau 1,5–2,5 và 6,5–7,5 phút); 18 lần chạy mô hình mới mỗi ngày"],
    ["Volume", "18,3 triệu bản ghi mưa (2024–2026) và 21,6 triệu bản ghi dự báo theo giờ; lịch sử 2016–2026 cỡ 50–95 triệu"],
    ["Veracity", "NEA có thể sửa số liệu cũ; 113 mã trạm khác nhau theo thời gian; 28 ngày API không có dữ liệu"],
    ["Variety", "Sự kiện theo trạm, lưới theo (mô hình, lần chạy, giờ hiệu lực), bản tin chữ theo vùng"],
  ];
  const cw = (W - 2 * M - 0.3) / 2, ch = 2.35;
  items.forEach((it, i) => card(s, M + (i % 2) * (cw + 0.3), 1.6 + Math.floor(i / 2) * (ch + 0.3), cw, ch, it[0], it[1], { headSize: 24, bodySize: 19 }));
  s.addNotes("Bốn đặc trưng dữ liệu lớn, mỗi cái đều có số đo. Điểm khó nhất là Veracity: dữ liệu đến muộn và có thể bị sửa, nên pipeline phải cho kết quả đúng bất kể thứ tự đến.");
}

// 5. Kiến trúc
{
  const s = content("Dữ liệu và kiến trúc", "Kappa + lakehouse: một đường xử lý cho live và lịch sử");
  const ih = 5.35, iw = ih * 1375 / 935;
  s.addImage({ path: ARCH, x: M, y: 1.45, w: iw, h: ih, altText: "Sơ đồ kiến trúc: nguồn, producer, Kafka, chu kỳ Spark, Delta, Postgres, web" });
  const tx = M + iw + 0.3, tw = W - M - tx;
  card(s, tx, 1.45, tw, 2.55, "Đường chậm", "Kafka → chu kỳ Spark 15 phút (1 JVM) → Delta → Postgres → web. Dự báo, điểm, lịch sử.");
  card(s, tx, 4.25, tw, 2.55, "Đường nhanh", "rf-alert đọc thẳng obs.rain, cập nhật mưa hiện tại mỗi 30 giây và cảnh báo mưa lớn.", { fill: "E8F6EC" });
  s.addNotes("Mọi dữ liệu, kể cả lịch sử, đi qua cùng một đường: producer hoặc replay vào Kafka, Spark xử lý theo chu kỳ 15 phút rồi ghi Delta bronze/silver/gold. Postgres chỉ là bản sao cho web. Tách đường nhanh cho mưa hiện tại vì Spark chạy theo chu kỳ để tiết kiệm RAM.");
}

// 6. Kappa vs Lambda
{
  const s = content("Dữ liệu và kiến trúc", "Vì sao chọn Kappa thay vì Lambda");
  const cw = (W - 2 * M - 0.3) / 2;
  card(s, M, 1.6, cw, 4.0, "Lambda", "• Hai đường xử lý: batch và speed\n• Cùng một logic viết hai lần, dễ lệch nhau\n• Live = lịch sử chỉ có thể được kiểm, không được bảo đảm\n• Hai hệ thường trực", { fill: "F4F4F4", bodySize: 16, headSize: 22 });
  card(s, M + cw + 0.3, 1.6, cw, 4.0, "Kappa (đề tài chọn)", "• Một đường streaming; replay đi qua cùng mã\n• Live = lịch sử vì cùng là một mã\n• Sửa dữ liệu cũ: MERGE theo khóa, tính lại khóa bị chạm\n• Một broker; Spark chỉ chạy trong chu kỳ", { bodySize: 16, headSize: 22 });
  note(s, M, 5.9, W - 2 * M, 0.8, "Huấn luyện mô hình vẫn là batch trên bảng gold, nhưng chỉ đọc kết quả của đường streaming, không lặp lại logic biến đổi.");
  s.addNotes("Lý do chính là tính đúng chứ không phải hiệu năng: mô hình học trên lịch sử và phục vụ trên live, nên hai bên phải xử lý giống hệt. Với Kappa chúng là một mã.");
}

// 7. L2 MERGE
pres.addSection({ title: "Tính đúng" });
{
  const s = content("Tính đúng", "L2 · Bỏ watermark, dựa vào MERGE lũy đẳng");
  card(s, M, 1.6, 5.9, 2.3, "Watermark làm mất dữ liệu", "Khi job đang chạy live, phát lại một ngày cũ: 24 832 / 24 832 bản ghi bị loại âm thầm, không có log.", { fill: "FBEAE6" });
  card(s, M, 4.15, 5.9, 2.5, "Mệnh đề 1", "Với (A1) cùng (khóa, ingest_time) thì cùng giá trị và (A2) silver luôn lưu ingest_time mới nhất: silver giữ giá trị của bản mới nhất, gold = f(silver), bất kể thứ tự và số lần giao.");
  const x2 = M + 6.2, w2 = W - M - x2;
  s.addText("Chứng minh tìm ra một lỗi mà kiểm thử bỏ sót", { x: x2, y: 1.6, w: w2, h: 0.5, fontSize: 18, bold: true, color: C.text2, isTextBox: true, margin: 0 });
  const steps = [["08:01", "giá trị 0", "đến trước"], ["08:03", "giá trị 0", "đến thứ hai"], ["08:02", "giá trị 0,2", "đến muộn nhất"]];
  steps.forEach((st, i) => {
    const y = 2.3 + i * 0.95;
    s.addShape(pres.shapes.OVAL, { x: x2, y: y + 0.05, w: 0.6, h: 0.6, fill: { color: i === 2 ? C.accent2 : C.accent1 }, line: { type: "none" }, objectName: "buoc " + (i + 1) });
    s.addText(String(i + 1), { x: x2, y: y + 0.05, w: 0.6, h: 0.6, fontSize: 16, bold: true, color: C.background1, align: "center", valign: "middle", isTextBox: true, margin: 0 });
    s.addText([{ text: st[0] + " · " + st[1], options: { bold: true, breakLine: true } }, { text: st[2], options: { color: C.accent4 } }],
      { x: x2 + 0.8, y, w: w2 - 0.8, h: 0.75, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "middle" });
  });
  card(s, x2, 5.25, w2, 1.4, "Mã cũ cho 0,2 · mã mới cho 0", "Đã sửa (luôn nâng ingest_time) và kiểm trên server bằng topic thử.", { fill: "FDF3E2", bodySize: 17 });
  s.addNotes("Watermark loại âm thầm dữ liệu phát lại, nên nhóm bỏ watermark, dựa vào MERGE theo khóa tự nhiên. Khi viết chứng minh phải nêu giả thiết A2, và phát hiện mã cũ không thỏa: nếu giá trị không đổi thì không nâng ingest_time, nên chuỗi sửa 0→0,2→0 với bản giữa đến muộn sẽ cho sai. Đã sửa và kiểm bằng chính phản ví dụ này.");
}

// 8. L3 quy tắc B
{
  const s = content("Tính đúng", "L3 · Quy tắc B: không dùng dự báo “chưa tồn tại”");
  s.addText("issue_time = init_time + 12 giờ", { x: M, y: 1.55, w: W - 2 * M, h: 0.7, fontSize: 28, bold: true, color: C.accent1, fontFace: THEME.headFontFace, isTextBox: true, margin: 0 });
  // trục thời gian
  const y0 = 3.25, x0 = M + 0.3, x1 = W - M - 0.3, scale = (x1 - x0) / 14;
  s.addShape(pres.shapes.LINE, { x: x0, y: y0, w: x1 - x0, h: 0, line: { color: C.accent4, width: 2 }, objectName: "truc thoi gian" });
  const marks = [[0, "init (lần chạy)", C.text2], [6.0, "GFS công bố (6,0 h)", C.accent4], [9.5, "JMA công bố (9,5 h)", C.accent4], [12, "issue_time (12 h)", C.accent2]];
  marks.forEach(([t, lab, col]) => {
    const x = x0 + t * scale;
    s.addShape(pres.shapes.OVAL, { x: x - 0.13, y: y0 - 0.13, w: 0.26, h: 0.26, fill: { color: col }, line: { type: "none" }, objectName: "moc " + lab });
    s.addText(lab, { x: x - 1.2, y: y0 + 0.25, w: 2.4, h: 0.6, fontSize: 13, color: C.text1, align: "center", isTextBox: true, margin: 0 });
  });
  const cw = (W - 2 * M - 0.6) / 3;
  card(s, M, 4.5, cw, 2.15, "Vấn đề", "previous_dayN của Open-Meteo không ghi lần chạy nào sinh ra giá trị.", { bodySize: 17 });
  card(s, M + cw + 0.3, 4.5, cw, 2.15, "Quy tắc B", "Chọn chu kỳ mới nhất trên lưới 00/06/12/18Z có thể sinh ra giá trị; không dùng thông tin về hạn.", { bodySize: 17 });
  card(s, M + 2 * (cw + 0.3), 4.5, cw, 2.15, "Mệnh đề 2", "B chỉ có thể chọn muộn hơn lần chạy thật, nên chỉ mất thông tin (IFS 6,3 %, JMA 9,4 %), không bao giờ rò rỉ.", { bodySize: 17, fill: "FDF3E2" });
  s.addNotes("Nếu gán sai thời điểm khởi tạo, mô hình được huấn luyện trên dự báo chưa có lúc phát hành và cho kết quả đẹp giả tạo. Quy tắc B luôn chọn lần chạy muộn hơn hoặc bằng lần chạy thật, cộng độ trễ giả định 12 giờ, lớn hơn mọi độ trễ thật đo được (tối đa 9,5 giờ). Kết quả: chỉ mất một ít thông tin, không rò rỉ.");
}

// 9. L4 kiểm chứng
{
  const s = content("Tính đúng", "L4 · Kiểm chứng bằng cách tính lại độc lập");
  const rows = [
    ["Script", "So cái gì với cái gì", "Kết quả"],
    ["verify_streaming_vs_gold", "Streaming với batch DuckDB, từng khóa", "13 / 13"],
    ["verify_serving", "Dự báo, điểm, kỹ năng với NumPy", "10 / 10"],
    ["verify_gold", "Batch với JSON thô; rò rỉ; trùng khóa", "49 / 49"],
    ["verify_postgres", "Delta với Postgres, quyền rf_reader", "43 / 43"],
    ["verify_model_versions", "Bản song song, ngưỡng 10/25 mm, hạn 6–7", "9 / 9"],
    ["Playwright (web)", "7 trang × 2 ngôn ngữ, admin, RSS", "26 / 26"],
  ];
  s.addTable(rows.map((r, i) => r.map((c, j) => ({ text: c, options: {
    bold: i === 0 || j === 2, color: i === 0 ? HEX.lt1 : (j === 2 ? HEX.accent1 : HEX.dk1),
    fill: { color: i === 0 ? HEX.dk2 : (i % 2 ? HEX.lt2 : HEX.lt1) }, fontSize: 15, valign: "middle",
    fontFace: j === 0 && i > 0 ? "Consolas" : undefined, align: j === 2 ? "center" : "left" } }))),
  { x: M, y: 1.6, w: 8.2, colW: [3.0, 3.9, 1.3], rowH: 0.55, border: { type: "solid", pt: 0.5, color: "D6E3E6" }, margin: [0.04, 0.12, 0.04, 0.12] });
  card(s, M + 8.5, 1.6, W - 2 * M - 8.5, 3.85, "Vì sao phải độc lập", "Nếu script kiểm dùng chung mã với phần được kiểm, một lỗi trong mã chung xuất hiện ở cả hai phía và phép so vẫn PASS. Nên mọi phép kiểm tính lại bằng DuckDB hoặc NumPy, không qua Spark.", { bodySize: 17 });
  note(s, M, 5.8, W - 2 * M, 0.7, "Giới hạn: chứng minh streaming khớp batch trên các khoảng ngày đã chạy; không phủ mọi thứ tự đến (chính vì thế mới cần Mệnh đề 1).");
  s.addNotes("Mỗi phần có một script tính lại độc lập rồi so từng khóa. Kết quả streaming trùng batch tới 0 sai lệch, phục vụ khớp mô hình tới 2e-16. Các phép kiểm này đã bắt được lỗi thật, ví dụ tệp Parquet thừa làm nhân đôi 73 613 khóa.");
}

// 10. Mô hình
pres.addSection({ title: "Mô hình và kết quả" });
{
  const s = content("Mô hình và kết quả", "Mô hình hiệu chỉnh cal-v1-pooled");
  s.addText("P(R ≥ τ | x) = σ(β₀ + βᵀx),   τ ∈ {1, 10, 25} mm", { x: M, y: 1.55, w: W - 2 * M, h: 0.7, fontSize: 24, color: C.text2, fontFace: THEME.headFontFace, isTextBox: true, margin: 0 });
  const cw = (W - 2 * M - 0.6) / 3;
  card(s, M, 2.55, cw, 3.1, "14 đặc trưng", "log(1 + dự báo) của 5 mô hình, sin/cos tháng, mưa quan trắc 24/72/168 giờ trước phát hành, cờ thiếu, one-hot hạn 1–5.", { bodySize: 17 });
  card(s, M + cw + 0.3, 2.55, cw, 3.1, "Lượng mưa", "OLS trên log(1 + R); trung vị cho MAE, kỳ vọng có hệ số smearing của Duan cho RMSE.", { bodySize: 17 });
  card(s, M + 2 * (cw + 0.3), 2.55, cw, 3.1, "Phục vụ", "Lưu JSON, Spark áp bằng biểu thức SQL. Bản CURRENT hiện cho người xem; các bản SHADOW chạy song song và được chấm điểm như nhau.", { bodySize: 17 });
  note(s, M, 5.95, W - 2 * M, 0.7, "Hạn 6–7: dữ liệu Previous Runs không đủ giờ, nên dùng mô hình riêng cal-far, gắn nhãn “độ tin cậy thấp”.");
  s.addNotes("Mô hình cố ý đơn giản: hồi quy logistic cho ba ngưỡng và OLS cho lượng mưa. Lý do sẽ thấy ở slide thí nghiệm: mô hình phức tạp hơn không thắng với khoảng 20 tháng dữ liệu.");
}

// 11. L1 & L5 offline
{
  const s = content("Mô hình và kết quả", "L1 · L5 · Dự báo thô kém hơn khí hậu, hiệu chỉnh vượt lên");
  const labels = ["AIFS", "IFS", "JMA", "GFS", "GEM", "Tỷ lệ mô hình", "Persistence", "Khí hậu", "cal-v1-pooled"];
  const vals = [-1.315, -1.222, -1.062, -0.949, -0.742, -0.585, -0.845, 0, 0.180];
  s.addChart(pres.charts.BAR, [{ name: "BSS", labels, values: vals }], {
    x: M, y: 1.5, w: 8.0, h: 5.3, barDir: "bar", showValue: true, dataLabelFormatCode: "0.00", dataLabelPosition: "outEnd",
    chartColors: [HEX.accent3, HEX.accent3, HEX.accent3, HEX.accent3, HEX.accent3, HEX.accent4, HEX.accent4, HEX.accent5, HEX.accent1],
    invertedColors: [HEX.accent3], showLegend: false, showTitle: true, title: "Brier Skill Score ≥ 1 mm, hạn 1–5 (139 280 mẫu kiểm định)",
    valAxisMinVal: -1.6, valAxisMaxVal: 0.4, valAxisMajorUnit: 0.4, ...AX, catAxisLabelPos: "low",
  });
  const x2 = M + 8.3, w2 = W - M - x2;
  stat(s, x2, 1.5, w2, "0,180", "BSS của cal-v1-pooled so với khí hậu dài hạn 2016–2025");
  stat(s, x2, 3.4, w2, "0,759", "ROC AUC; mô hình thô chỉ 0,585–0,625");
  note(s, x2, 5.4, w2, 1.3, "BSS dương ở mọi hạn 1–5 và mọi mùa, không chỉ trên số gộp.");
  s.addNotes("Đây là bằng chứng cho L1: cả năm mô hình thô có BSS từ −0,74 đến −1,32, tức Brier gấp 1,7–2,3 lần khí hậu. Sau hiệu chỉnh BSS 0,180, AUC 0,759. Tham chiếu là khí hậu dài hạn của từng trạm.");
}

// 12. Theo hạn và mùa
{
  const s = content("Mô hình và kết quả", "Kỹ năng giảm theo hạn và gần bằng 0 ở giữa mùa 1");
  const cw = (W - 2 * M - 0.4) / 2;
  s.addChart(pres.charts.BAR, [{ name: "BSS", labels: ["Hạn 1", "Hạn 2", "Hạn 3", "Hạn 4", "Hạn 5"], values: [0.212, 0.203, 0.180, 0.160, 0.146] }], {
    x: M, y: 1.5, w: cw, h: 4.4, barDir: "col", showValue: true, dataLabelFormatCode: "0.000", dataLabelPosition: "outEnd",
    chartColors: [HEX.accent1], showLegend: false, showTitle: true, title: "BSS theo hạn", valAxisMinVal: 0, valAxisMaxVal: 0.3, valAxisMajorUnit: 0.1, ...AX,
  });
  s.addChart(pres.charts.BAR, [{ name: "BSS", labels: ["Đông Bắc (12–3)", "Giữa mùa 1 (4–5)", "Tây Nam (6–9)", "Giữa mùa 2 (10–11)"], values: [0.274, 0.029, 0.200, 0.149] }], {
    x: M + cw + 0.4, y: 1.5, w: cw, h: 4.4, barDir: "col", showValue: true, dataLabelFormatCode: "0.000", dataLabelPosition: "outEnd",
    chartColors: [HEX.accent1, HEX.accent2, HEX.accent1, HEX.accent1], showLegend: false, showTitle: true, title: "BSS theo mùa gió", valAxisMinVal: 0, valAxisMaxVal: 0.3, valAxisMajorUnit: 0.1, ...AX,
  });
  note(s, M, 6.1, W - 2 * M, 0.7, "Giữa mùa 1 là mưa dông đối lưu buổi chiều, đúng loại mưa mà mô hình 9–25 km không phân giải được.");
  s.addNotes("Kỹ năng giảm đều từ 0,212 ở hạn 1 xuống 0,146 ở hạn 5. Theo mùa, Đông Bắc tốt nhất, còn tháng 4–5 gần như không có kỹ năng vì mưa dông nhỏ và ngắn.");
}

// 13. Trực tuyến
{
  const s = content("Mô hình và kết quả", "Kỹ năng trực tuyến thấp hơn offline và đang giảm");
  s.addChart(pres.charts.LINE, [
    { name: "Offline (kiểm định)", labels: ["1", "2", "3", "4", "5"], values: [0.212, 0.203, 0.180, 0.160, 0.146] },
    { name: "Trực tuyến 25/10–24/11", labels: ["1", "2", "3", "4", "5"], values: [0.177, 0.186, 0.111, 0.133, 0.110] },
    { name: "Trực tuyến 25/11–08/12", labels: ["1", "2", "3", "4", "5"], values: [0.058, 0.085, 0.027, -0.022, -0.068] },
  ], {
    x: M, y: 1.5, w: 8.0, h: 5.3, chartColors: [HEX.accent4, HEX.accent1, HEX.accent3], lineSize: 3, lineDataSymbolSize: 8,
    showLegend: true, legendPos: "b", legendFontSize: 12, legendColor: HEX.dk1, showTitle: true, title: "BSS ≥ 1 mm theo hạn (ngày)",
    valAxisMinVal: -0.1, valAxisMaxVal: 0.25, valAxisMajorUnit: 0.05, valAxisLabelFormatCode: "0.00", ...AX,
  });
  const x2 = M + 8.3, w2 = W - M - x2;
  stat(s, x2, 1.5, w2, "57,7 %", "xác suất trung bình đã báo từ 25/11 …", C.accent3);
  stat(s, x2, 3.3, w2, "48,7 %", "… trong khi tần suất mưa thật chỉ có", C.text2);
  note(s, x2, 5.2, w2, 1.5, "Lệch hiệu chuẩn, bắt được bởi web.model_health (ECE 30 ngày > 0,05). Nguyên nhân chưa xác định; theo dõi và huấn luyện lại.");
  s.addNotes("Nhóm trình bày cả số không đẹp. Tháng đầu trực tuyến gần offline; từ 25/11 hạn 4–5 có BSS âm vì dự báo báo mưa nhiều hơn thực tế khoảng 9 điểm phần trăm. Giả thuyết là tháng 11–12 khô bất thường, chưa kiểm. Mô hình thô và bản tin NEA vẫn âm sâu, nên L1 vẫn đứng.");
}

// 14. Thí nghiệm
{
  const s = content("Mô hình và kết quả", "Thí nghiệm: phần lớn kết quả âm tính, và điều đó có ích");
  const rows = [
    ["Thí nghiệm", "Kết quả", "Quyết định"],
    ["Đặc trưng đồng thuận", "ΔBSS +0,004, KTC 95 % [−0,002; +0,010]", "Không"],
    ["HistGradientBoosting", "BSS 0,141 so với 0,180", "Không"],
    ["Analog bằng LSH", "BSS 0,093; LSH trùng 91 % kNN", "Không"],
    ["Hiệu chỉnh Platt theo mùa", "Không hơn Platt chung; 10 mm kém đi", "Không"],
    ["Dự báo theo vùng", "BSS so với khí hậu vùng +0,29 / +0,23 / +0,11", "Triển khai"],
    ["Biến NWP mới (holdout)", "≥ 1 mm: +0,038 [+0,014; +0,065]", "Chạy SHADOW"],
  ];
  s.addTable(rows.map((r, i) => r.map((c, j) => ({ text: c, options: {
    bold: i === 0 || j === 2, color: i === 0 ? HEX.lt1 : (j === 2 ? (c === "Không" ? HEX.accent4 : HEX.accent1) : HEX.dk1),
    fill: { color: i === 0 ? HEX.dk2 : (i % 2 ? HEX.lt2 : HEX.lt1) }, fontSize: 15, valign: "middle" } }))),
  { x: M, y: 1.55, w: W - 2 * M, colW: [3.6, 6.1, 2.43], rowH: 0.58, border: { type: "solid", pt: 0.5, color: "D6E3E6" }, margin: [0.04, 0.12, 0.04, 0.12] });
  note(s, M, 5.85, W - 2 * M, 0.9, "Tín hiệu chính chỉ có một chiều (mức mưa các mô hình đồng thuận) và dữ liệu chỉ ~20 tháng: mô hình linh hoạt hơn học thêm nhiễu.");
  s.addNotes("Tiêu chí triển khai là khoảng tin cậy bootstrap theo khối không chứa 0. Phần lớn biến thể không đạt. Biến NWP mới (độ ẩm, điểm sương, mây, áp suất, CAPE) có ý nghĩa ở 1 mm trên cả dev và holdout, kể cả sau Bonferroni, nên bước tiếp là tải đủ 24 ô và chạy SHADOW ba tuần.");
}

// 15. Vận hành
pres.addSection({ title: "Vận hành" });
{
  const s = content("Vận hành", "L6 · Chạy liên tục trên một máy 5,8 GB dùng chung");
  const cw = (W - 2 * M - 0.9) / 4;
  stat(s, M, 1.6, cw, "99,9 %", "1 392 / 1 393 chu kỳ ok từ 23/11");
  stat(s, M + (cw + 0.3), 1.6, cw, "191 s", "trung vị một chu kỳ; p95 278 s trên 900 s");
  stat(s, M + 2 * (cw + 0.3), 1.6, cw, "365 MB", "RAM thường trực lúc rảnh; Spark = 0");
  stat(s, M + 3 * (cw + 0.3), 1.6, cw, "4,3 GB", "dữ liệu trên server; Postgres 426 MB");
  const hw = (W - 2 * M - 0.3) / 2;
  card(s, M, 4.0, hw, 2.6, "Sự cố 23/11: mất mạng nhiều giờ", "Cron chạy tiếp từ checkpoint; Kafka giữ bản ghi 7 ngày nên không mất quan trắc.", { bodySize: 17 });
  card(s, M + hw + 0.3, 4.0, hw, 2.6, "Sự cố 26–27/11: treo 22 giờ", "Thêm watchdog phần cứng và cron @reboot tự nạp bù khoảng mất; 26/11 đủ 24 giờ, 86/88 trạm có nhãn hợp lệ.", { bodySize: 17 });
  s.addNotes("Spark không chạy thường trực mà theo chu kỳ 15 phút, nên RAM lúc rảnh bằng 0; điều này chỉ làm được vì job không giữ trạng thái (nhờ bỏ watermark). Hai sự cố thật đã được xử lý bằng cơ chế tự phục hồi.");
}

// 16. Web
{
  const s = content("Vận hành", "Rainline: dự báo và độ tin cậy công khai trên web");
  const iw = (W - 2 * M - 0.3) / 2, ih = iw * 1350 / 1920;
  s.addImage({ path: path.join(IMG, "web_forecast.png"), x: M, y: 1.55, w: iw, h: ih, altText: "Trang Dự báo: dải 7 ngày và bản đồ xác suất theo trạm" });
  s.addImage({ path: path.join(IMG, "web_accuracy.png"), x: M + iw + 0.3, y: 1.55, w: iw, h: ih, altText: "Trang Độ tin cậy: reliability so với NEA và ECMWF thô" });
  s.addText("Dự báo 7 ngày theo trạm và vùng, xác suất nói bằng lời", { x: M, y: 1.65 + ih, w: iw, h: 0.5, fontSize: 14, color: C.text1, isTextBox: true, margin: 0 });
  s.addText("Kỹ năng thật của dự báo đã phát hành, so với NEA và mô hình thô", { x: M + iw + 0.3, y: 1.65 + ih, w: iw, h: 0.5, fontSize: 14, color: C.text1, isTextBox: true, margin: 0 });
  s.addText("quantumenia.taila0fc26.ts.net:10000", { x: M, y: 6.35, w: W - 2 * M, h: 0.45, fontSize: 18, bold: true, color: C.accent1, isTextBox: true, margin: 0,
    hyperlink: { url: "https://quantumenia.taila0fc26.ts.net:10000" } });
  s.addNotes("Có thể mở trực tiếp trang web để demo: trang Dự báo với dải 7 ngày, bảng vùng, và trang Độ tin cậy cho thấy người xem tự kiểm được L1 và L5.");
}

// 17. Kết luận
pres.addSection({ title: "Kết luận" });
{
  const s = pres.addSlide({ masterName: "Tieu de toi", sectionTitle: "Kết luận" }); n++;
  s.addText("Tính đúng không nên phụ thuộc thứ tự dữ liệu đến", { placeholder: "title" });
  s.addText([
    { text: "MERGE lũy đẳng + quy tắc B cho kết quả chứng minh được; kiểm chứng độc lập cho thấy nó đúng trên dữ liệu thật", options: { bullet: true, breakLine: true } },
    { text: "Hiệu chỉnh đưa BSS từ âm lên 0,180; kỹ năng trực tuyến thấp hơn và cần theo dõi", options: { bullet: true, breakLine: true } },
    { text: "Tiếp theo: cal-v2 với biến NWP mới chạy SHADOW, khoảng tin cậy cho kỹ năng trực tuyến, huấn luyện lại định kỳ", options: { bullet: true } },
  ], { placeholder: "body", paraSpaceAfter: 8 });
  s.addNotes("Ba bài học: tính đúng độc lập với thứ tự đến; kiểm soát rò rỉ quan trọng ngang chọn thuật toán; kỹ năng offline không phải kỹ năng thật. Cảm ơn giảng viên và các bạn đã lắng nghe.");
}

(async () => {
  const file = path.join(OUT, "rainline_slides.pptx");
  await pres.writeFile({ fileName: file });
  await applyTheme(file, THEME);
  console.log("wrote", file, n, "slides");
})();
