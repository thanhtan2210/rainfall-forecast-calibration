/** Mở mọi trang ở cả hai ngôn ngữ: HTTP 200, không lỗi console, bản đồ dựng xong; /admin cần mật khẩu. */
import { expect, test } from "@playwright/test";

const PUBLIC = ["", "/now", "/forecast", "/alerts", "/history", "/accuracy", "/station/S06"];
const MAPS = new Set(["", "/now", "/forecast", "/alerts", "/history"]);
const ADMIN = ["/admin", "/admin/ops", "/admin/models", "/admin/data"];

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
