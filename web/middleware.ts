import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";
import { routing } from "./i18n/routing";

const intl = createMiddleware(routing);

/** Basic Auth cho trang nội bộ /<locale>/admin/* (mật khẩu RF_WEB_ADMIN_PASSWORD; người dùng bất kỳ). */
function adminAllowed(req: NextRequest): boolean {
  const pw = process.env.RF_WEB_ADMIN_PASSWORD;
  if (!pw) return false; // chưa đặt mật khẩu → khóa hẳn
  const h = req.headers.get("authorization") ?? "";
  if (!h.startsWith("Basic ")) return false;
  const raw = atob(h.slice(6));
  const pass = raw.slice(raw.indexOf(":") + 1);
  return pass === pw;
}

export default function middleware(req: NextRequest) {
  if (/^\/(vi|en)\/admin(\/|$)/.test(req.nextUrl.pathname) && !adminAllowed(req)) {
    return new NextResponse("Unauthorized", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="rainfall-admin"' } });
  }
  const res = intl(req);
  // Sau proxy (Tailscale, Cloudflare Tunnel) Next thấy host nội bộ localhost:3100 → Location tuyệt đối sai;
  // dựng lại theo tên miền trình duyệt gửi lên (x-forwarded-host / host); Next bắt buộc Location tuyệt đối.
  const loc = res.headers.get("location");
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
  if (loc && host) {
    const u = new URL(loc, req.url);
    const proto = req.headers.get("x-forwarded-proto") ?? (host.startsWith("localhost") ? "http" : "https");
    res.headers.set("location", `${proto.split(",")[0]}://${host.split(",")[0]}${u.pathname}${u.search}${u.hash}`);
  }
  return res;
}

export const config = { matcher: ["/((?!api|_next|_vercel|.*\\..*).*)"] };
