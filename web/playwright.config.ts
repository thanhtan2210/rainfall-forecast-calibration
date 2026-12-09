import { defineConfig } from "@playwright/test";

// e2e (giao diện): WEB_URL (mặc định http://localhost:3100), mật khẩu admin WEB_ADMIN_PASSWORD.
// data (số liệu, không trình duyệt): RF_PG_READER_DSN; chạy với NODE_OPTIONS=--conditions=react-server (npm run test:data).
export default defineConfig({
  timeout: 120_000,
  reporter: [["list"]],
  projects: [
    { name: "e2e", testDir: "e2e", use: { baseURL: process.env.WEB_URL ?? "http://localhost:3100", viewport: { width: 1280, height: 900 } } },
    { name: "data", testDir: "tests" },
  ],
});
