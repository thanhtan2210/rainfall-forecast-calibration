/** Mở mọi trang ở cả hai ngôn ngữ: HTTP 200, không lỗi console, bản đồ dựng xong; /admin cần mật khẩu. */
import { expect, test } from "@playwright/test";

const PUBLIC = ["", "/singapore", "/vn/forecast?lead=2&mm=5", "/vn/now", "/vn/now?view=week", "/vn/forecast", "/vn/history", "/vn/station/48802?tab=climate", "/vn/alerts", "/vn/accuracy", "/vn/station/48802", "/now", "/forecast", "/alerts", "/history", "/accuracy", "/station/S06", "/station/S06?tab=climate", "/blog", "/blog?kind=outlook", "/blog/month-2026-10", "/blog/heavy-rain-2026-11-06"];
const MAPS = new Set(["", "/singapore", "/vn/forecast?lead=2&mm=5", "/vn/now", "/vn/now?view=week", "/vn/forecast", "/vn/history", "/vn/alerts", "/now", "/forecast", "/alerts", "/history", "/blog/heavy-rain-2026-11-06"]);
const ADMIN = ["/admin", "/admin/ops", "/admin/models", "/admin/data", "/admin/posts", "/admin/posts/new"];

for (const locale of ["vi", "en"]) {
  for (const path of PUBLIC) {
    test(`${locale}${path || "/"}`, async ({ page }) => {
      const errors: string[] = [];
      page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
      page.on("pageerror", (e) => errors.push(String(e)));
      const r = await page.goto(`/${locale}${path}`);
      expect(r?.status()).toBe(200);
      await expect(page.locator("h1").first()).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("lang", locale);
      if (MAPS.has(path)) await expect(page.locator("canvas.maplibregl-canvas").first()).toBeVisible({ timeout: 30_000 });
      await page.waitForTimeout(1500);
      expect(errors).toEqual([]);
    });
  }
}

test("trạm không tồn tại → 404", async ({ page }) => {
  expect((await page.goto("/vi/station/NOPE"))?.status()).toBe(404);
});

test("/admin không có mật khẩu → 401", async ({ request }) => {
  for (const p of ADMIN) expect((await request.get(`/vi${p}`)).status()).toBe(401);
});

test("/admin có mật khẩu → 200", async ({ browser }) => {
  const pw = process.env.WEB_ADMIN_PASSWORD;
  test.skip(!pw, "chưa đặt WEB_ADMIN_PASSWORD");
  const ctx = await browser.newContext({ httpCredentials: { username: "admin", password: pw! } });
  const page = await ctx.newPage();
  for (const p of ADMIN) expect((await page.goto(`/en${p}`))?.status()).toBe(200);
  await ctx.close();
});

test("/api/health", async ({ request }) => {
  const r = await request.get("/api/health");
  expect([200, 503]).toContain(r.status());
  expect(await r.json()).toHaveProperty("ok");
});

test("RSS blog", async ({ request }) => {
  const r = await request.get("/api/rss?lang=vi");
  expect(r.status()).toBe(200);
  expect(r.headers()["content-type"]).toContain("rss");
  expect(await r.text()).toContain("<item>");
});

test("CSV và trạm của tôi", async ({ request }) => {
  const fc = await request.get("/api/csv?type=forecast");
  expect(fc.status()).toBe(200);
  expect(fc.headers()["content-type"]).toContain("text/csv");
  expect((await fc.text()).split(/\r?\n/)[0]).toContain("station_id,station_name");
  expect((await request.get("/api/csv?type=daily&station=S06")).status()).toBe(200);
  expect((await request.get("/api/csv?type=daily&station=bad;id")).status()).toBe(400);
  const my = await (await request.get("/api/my?ids=S06,S24,zz-1")).json();
  expect(my.map((r: { station_id: string }) => r.station_id).sort()).toEqual(["S06", "S24"]);
});

test("trình soạn: tạo nháp → đăng → hiện trên /blog → xóa", async ({ browser }) => {
  const pw = process.env.WEB_ADMIN_PASSWORD;
  test.skip(!pw, "chưa đặt WEB_ADMIN_PASSWORD");
  const ctx = await browser.newContext({ httpCredentials: { username: "admin", password: pw! } });
  const page = await ctx.newPage();
  const slug = `e2e-${Date.now()}`;
  let created = false;
  try {
    await page.goto("/vi/admin/posts/new");
    await page.getByPlaceholder("Tiêu đề bài").fill("Bài thử e2e");
    await page.locator('input[name="slug"]').fill(slug);
    await page.getByPlaceholder(/^Viết nội dung bằng Markdown/).fill("## Mục một\n\nĐoạn **đậm**.");
    await expect(page.locator(".prose-rf h2")).toHaveText("Mục một");          // xem trước trực tiếp
    await page.getByRole("button", { name: "Lưu" }).click();
    await page.waitForURL(/\/admin\/posts\/\d+/);
    created = true;
    expect((await page.request.get(`/vi/blog/${slug}`)).status()).toBe(404);    // nháp: chưa công khai
    await page.locator('select[name="status"]').selectOption("published");
    await page.getByRole("button", { name: "Lưu" }).click();
    await expect(page.getByText("✓ Đã lưu")).toBeVisible();
    const pub = await ctx.newPage();
    await pub.goto(`/vi/blog/${slug}`);
    await expect(pub.locator("h1")).toHaveText("Bài thử e2e");
    await expect(pub.locator(".prose-rf strong")).toHaveText("đậm");
    page.on("dialog", (d) => d.accept());
    await page.getByRole("button", { name: "Xóa bài" }).click();
    await page.waitForURL(/\/admin\/posts$/);
    expect((await pub.request.get(`/vi/blog/${slug}?x=${Date.now()}`)).status()).toBe(404);
    created = false;
  } finally {
    // dọn bài thử nếu test hỏng giữa chừng
    if (created) { page.on("dialog", (d) => d.accept()); await page.getByRole("button", { name: "Xóa bài" }).click().catch(() => {}); }
    await ctx.close();
  }
});

test("Dự báo: bảng theo vùng và ô đọc số liệu", async ({ page }) => {
  await page.goto("/vi/forecast");
  await expect(page.getByRole("heading", { name: /Theo vùng/ })).toBeVisible();
  await expect(page.locator("tbody tr th", { hasText: "Tây" })).toBeVisible();
  await page.getByRole("radio", { name: /mưa to/ }).click();
  await expect(page.getByRole("radio", { name: /mưa to/ })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText("Đọc số liệu thế nào?")).toBeVisible();
});
