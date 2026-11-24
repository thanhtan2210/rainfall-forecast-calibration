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
  return intl(req);
}

export const config = { matcher: ["/((?!api|_next|_vercel|.*\\..*).*)"] };
