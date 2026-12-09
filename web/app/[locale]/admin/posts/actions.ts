"use server";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { blogPool, KINDS, requireAdmin, slugify, type Kind } from "@/lib/blog";

export type SaveState = { error?: string; ok?: string };

/** Lưu bài (tạo mới khi không có id). Bài tự động sửa tay → edited = true (build_blog_posts không ghi đè). */
export async function savePost(_prev: SaveState, form: FormData): Promise<SaveState> {
  await requireAdmin();
  const s = (k: string) => String(form.get(k) ?? "").trim();
  const id = Number(form.get("id")) || null;
  const locale = s("locale") || "vi";
  const title_vi = s("title_vi"), title_en = s("title_en");
  if (!title_vi && !title_en) return { error: "title" };
  const slug = slugify(s("slug") || title_en || title_vi);
  if (!slug) return { error: "slug" };
  const kind = (KINDS.includes(s("kind") as Kind) ? s("kind") : "note") as Kind;
  const status = s("status") === "published" ? "published" : "draft";
  const tags = s("tags").split(",").map((x) => slugify(x)).filter(Boolean).slice(0, 8);
  const pub = s("published_at");
  const publishedAt = status === "published" ? (pub ? new Date(pub).toISOString() : new Date().toISOString()) : (pub ? new Date(pub).toISOString() : null);
  const vals = [slug, kind, status, title_vi, title_en, s("summary_vi"), s("summary_en"),
    String(form.get("body_vi") ?? ""), String(form.get("body_en") ?? ""), tags, publishedAt];
  let newId = id;
  try {
    if (id) {
      await blogPool().query(`UPDATE blog.post SET slug = $1, kind = $2, status = $3, title_vi = $4, title_en = $5, summary_vi = $6,
        summary_en = $7, body_vi = $8, body_en = $9, tags = $10, published_at = $11, edited = edited OR auto, updated_at = now()
        WHERE id = $12`, [...vals, id]);
    } else {
      const r = await blogPool().query(`INSERT INTO blog.post (slug, kind, status, title_vi, title_en, summary_vi, summary_en, body_vi,
        body_en, tags, published_at) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) RETURNING id`, vals);
      newId = r.rows[0].id;
    }
  } catch (e) {
    return { error: (e as { code?: string }).code === "23505" ? "slugTaken" : "db" };
  }
  revalidatePath(`/${locale}/blog`, "layout");
  revalidatePath(`/${locale === "vi" ? "en" : "vi"}/blog`, "layout");
  revalidatePath("/", "layout");
  if (!id) redirect(`/${locale}/admin/posts/${newId}?saved=1`);
  return { ok: new Date().toISOString() };
}

export async function deletePost(form: FormData) {
  await requireAdmin();
  const id = Number(form.get("id"));
  const locale = String(form.get("locale") ?? "vi");
  if (id) await blogPool().query("DELETE FROM blog.post WHERE id = $1", [id]);
  revalidatePath("/", "layout");
  redirect(`/${locale}/admin/posts`);
}
