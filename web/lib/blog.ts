import "server-only";
import { headers } from "next/headers";
import { Pool } from "pg";
import { query } from "@/lib/db";

/** Blog: đọc bằng rf_reader (lib/db), ghi bằng rf_blog (RF_PG_BLOG_DSN, chỉ có quyền trên blog.post — sql/blog.sql). */

export type Kind = "note" | "weekly" | "monthly" | "event" | "outlook";
export const KINDS: Kind[] = ["note", "weekly", "monthly", "event", "outlook"];
// nhận định dự báo ra mỗi ngày: chỉ hiện khi lọc đúng loại, không lẫn vào "Tất cả" / bài mới ở trang chủ
const KIND_FILTER = "($1::text IS NULL AND kind <> 'outlook' OR kind = $1)";
export type PostRow = {
  id: number; slug: string; kind: Kind; status: "draft" | "published";
  title_vi: string; title_en: string; summary_vi: string; summary_en: string; body_vi: string; body_en: string;
  tags: string[]; data: Record<string, unknown> | null; auto: boolean; edited: boolean;
  published_at: string | null; created_at: string; updated_at: string;
};
export type PostCard = Pick<PostRow, "id" | "slug" | "kind" | "tags" | "published_at" | "data"> & { title: string; summary: string };

const lang = (locale: string) => (locale === "en" ? "en" : "vi");
/** Tiêu đề / tóm tắt theo locale; thiếu bản dịch thì dùng ngôn ngữ còn lại. */
const pick = (l: "vi" | "en") =>
  `coalesce(nullif(title_${l}, ''), title_${l === "vi" ? "en" : "vi"}) AS title, coalesce(nullif(summary_${l}, ''), summary_${l === "vi" ? "en" : "vi"}) AS summary`;

export const listPublished = (locale: string, opts: { kind?: string; limit?: number; offset?: number } = {}) =>
  query<PostCard>(`
    SELECT id, slug, kind, tags, published_at, ${pick(lang(locale))},
           CASE WHEN kind = 'note' THEN NULL ELSE data END AS data
    FROM blog.post WHERE status = 'published' AND published_at <= now() AND ${KIND_FILTER}
    ORDER BY published_at DESC LIMIT $2 OFFSET $3`, [opts.kind ?? null, opts.limit ?? 24, opts.offset ?? 0]);

export const countPublished = async (kind?: string) =>
  (await query<{ n: number }>(`SELECT count(*) AS n FROM blog.post WHERE status = 'published' AND published_at <= now() AND ${KIND_FILTER}`, [kind ?? null]))[0].n;

export const getPublished = async (slug: string) =>
  (await query<PostRow>("SELECT * FROM blog.post WHERE slug = $1 AND status = 'published' AND published_at <= now()", [slug]))[0] ?? null;

/** Bài trước / sau (theo thời gian đăng) để điều hướng cuối bài. */
export const neighbours = (locale: string, publishedAt: string, kind?: string) => {
  // nhận định nối với nhận định; các loại khác bỏ qua nhận định
  const same = kind === "outlook" ? "kind = 'outlook'" : "kind <> 'outlook'";
  return query<{ slug: string; title: string; dir: "prev" | "next" }>(`
    (SELECT slug, ${pick(lang(locale))}, 'prev' AS dir FROM blog.post WHERE status = 'published' AND ${same} AND published_at < $1 ORDER BY published_at DESC LIMIT 1)
    UNION ALL
    (SELECT slug, ${pick(lang(locale))}, 'next' AS dir FROM blog.post WHERE status = 'published' AND ${same} AND published_at > $1 AND published_at <= now() ORDER BY published_at LIMIT 1)`,
  [publishedAt]);
};

/** Nhận định dự báo mới nhất (trang Dự báo). */
export const latestOutlook = async (locale: string) =>
  (await query<{ slug: string; title: string; summary: string; published_at: string }>(`
    SELECT slug, ${pick(lang(locale))}, published_at FROM blog.post
    WHERE kind = 'outlook' AND status = 'published' AND published_at <= now() ORDER BY published_at DESC LIMIT 1`))[0] ?? null;

// ---- nội bộ (trình soạn)

export const adminList = () =>
  query<Pick<PostRow, "id" | "slug" | "kind" | "status" | "title_vi" | "title_en" | "auto" | "edited" | "published_at" | "updated_at">>(
    "SELECT id, slug, kind, status, title_vi, title_en, auto, edited, published_at, updated_at FROM blog.post ORDER BY coalesce(published_at, created_at) DESC");
export const adminGet = async (id: number) => (await query<PostRow>("SELECT * FROM blog.post WHERE id = $1", [id]))[0] ?? null;

const g = globalThis as unknown as { __rfBlogPool?: Pool };
export function blogPool(): Pool {
  if (!process.env.RF_PG_BLOG_DSN) throw new Error("Thiếu RF_PG_BLOG_DSN (ops/remote.sh pg-blog-setup)");
  return (g.__rfBlogPool ??= new Pool({ connectionString: process.env.RF_PG_BLOG_DSN, max: 2, idleTimeoutMillis: 30_000, options: "-c TimeZone=UTC" }));
}

/** Server Action gọi được từ mọi đường dẫn (không chỉ /admin) → tự kiểm Basic Auth như middleware. */
export async function requireAdmin() {
  const pw = process.env.RF_WEB_ADMIN_PASSWORD;
  const h = (await headers()).get("authorization") ?? "";
  if (!pw || !h.startsWith("Basic ")) throw new Error("Unauthorized");
  const raw = atob(h.slice(6));
  if (raw.slice(raw.indexOf(":") + 1) !== pw) throw new Error("Unauthorized");
}

/** slug: chữ thường không dấu, số, gạch nối. */
export function slugify(s: string): string {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D")
    .toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80);
}
