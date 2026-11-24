import { listPublished } from "@/lib/blog";

export const revalidate = 300;

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** RSS 2.0 của blog: /api/rss?lang=vi|en, 30 bài mới nhất. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const lang = url.searchParams.get("lang") === "en" ? "en" : "vi";
  const base = `${req.headers.get("x-forwarded-proto") ?? url.protocol.replace(":", "")}://${req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? url.host}`;
  const posts = await listPublished(lang, { limit: 30 });
  const items = posts.map((p) => `
    <item>
      <title>${esc(p.title)}</title>
      <link>${base}/${lang}/blog/${p.slug}</link>
      <guid isPermaLink="true">${base}/${lang}/blog/${p.slug}</guid>
      <pubDate>${new Date(p.published_at!).toUTCString()}</pubDate>
      <category>${p.kind}</category>
      <description>${esc(p.summary)}</description>
    </item>`).join("");
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>${lang === "vi" ? "Mưa Singapore — Bài viết" : "Singapore Rain — Posts"}</title>
    <link>${base}/${lang}/blog</link>
    <description>${lang === "vi" ? "Tổng kết mưa, sự kiện mưa lớn và ghi chú" : "Rainfall summaries, heavy-rain events and notes"}</description>
    <language>${lang}</language>${items}
  </channel>
</rss>`;
  return new Response(xml, { headers: { "Content-Type": "application/rss+xml; charset=utf-8", "Cache-Control": "public, max-age=300" } });
}
