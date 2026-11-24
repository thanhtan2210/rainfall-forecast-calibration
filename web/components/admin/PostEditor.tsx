"use client";
import { useTranslations } from "next-intl";
import { useActionState, useRef, useState } from "react";
import { deletePost, savePost, type SaveState } from "@/app/[locale]/admin/posts/actions";
import Markdown from "@/components/Markdown";

export type EditorPost = {
  id?: number; slug: string; kind: string; status: string; tags: string[]; published_at: string | null; auto?: boolean; edited?: boolean;
  title_vi: string; title_en: string; summary_vi: string; summary_en: string; body_vi: string; body_en: string;
};
type L = "vi" | "en";

// chèn cú pháp Markdown quanh vùng chọn
const TOOLS: { k: string; label: string; wrap: [string, string]; ph: string }[] = [
  { k: "h2", label: "H2", wrap: ["\n## ", "\n"], ph: "Tiêu đề" },
  { k: "h3", label: "H3", wrap: ["\n### ", "\n"], ph: "Tiêu đề nhỏ" },
  { k: "bold", label: "B", wrap: ["**", "**"], ph: "chữ đậm" },
  { k: "italic", label: "I", wrap: ["_", "_"], ph: "chữ nghiêng" },
  { k: "list", label: "•", wrap: ["\n- ", ""], ph: "mục" },
  { k: "olist", label: "1.", wrap: ["\n1. ", ""], ph: "mục" },
  { k: "quote", label: "❝", wrap: ["\n> ", "\n"], ph: "trích dẫn" },
  { k: "link", label: "🔗", wrap: ["[", "](https://)"], ph: "chữ liên kết" },
  { k: "image", label: "🖼", wrap: ["![", "](https://)"], ph: "mô tả ảnh" },
  { k: "table", label: "▦", wrap: ["\n| Cột 1 | Cột 2 |\n|---|---|\n| ", " | |\n"], ph: "ô" },
];

const toLocalInput = (iso: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

/** Trình soạn bài: hai ngôn ngữ (tab), thanh công cụ Markdown, xem trước trực tiếp, nháp / đăng, xóa. */
export default function PostEditor({ post, locale }: { post: EditorPost; locale: string }) {
  const t = useTranslations("posts");
  const [state, action, pending] = useActionState<SaveState, FormData>(savePost, {});
  const [lang, setLang] = useState<L>(locale === "en" ? "en" : "vi");
  const [view, setView] = useState<"split" | "write" | "preview">("split");
  const [f, setF] = useState(post);
  const area = useRef<HTMLTextAreaElement>(null);
  const set = (k: keyof EditorPost, v: string) => setF((p) => ({ ...p, [k]: v }));
  const body = f[`body_${lang}`];

  const apply = (wrap: [string, string], ph: string) => {
    const el = area.current;
    if (!el) return;
    const { selectionStart: a, selectionEnd: b, value } = el;
    const sel = value.slice(a, b) || ph;
    const next = value.slice(0, a) + wrap[0] + sel + wrap[1] + value.slice(b);
    set(`body_${lang}`, next);
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(a + wrap[0].length, a + wrap[0].length + sel.length); });
  };
  const words = (s: string) => (s.trim() ? s.trim().split(/\s+/).length : 0);
  const input = "w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm";
  const pill = (on: boolean) => `rounded-md border px-2.5 py-1 text-sm ${on ? "border-accent font-medium" : "border-line text-ink-2 hover:text-ink"}`;

  return (
    <form action={action} className="space-y-4">
      <input type="hidden" name="id" value={post.id ?? ""} />
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="kind" value={f.kind} />
      {/* cả hai ngôn ngữ luôn được gửi, tab chỉ đổi phần đang hiển thị */}
      {(["vi", "en"] as const).map((l) => (
        <span key={l} hidden>
          <input name={`title_${l}`} value={f[`title_${l}`]} readOnly />
          <input name={`summary_${l}`} value={f[`summary_${l}`]} readOnly />
          <textarea name={`body_${l}`} value={f[`body_${l}`]} readOnly />
        </span>
      ))}

      {post.auto && <p className="card p-3 text-sm text-ink-2">⚙ {t(post.edited ? "autoEdited" : "autoNote")}</p>}

      <div className="card grid gap-3 p-4 md:grid-cols-[1fr_12rem_14rem]">
        <label className="space-y-1 text-sm">
          <span className="text-ink-2">{t("slug")}</span>
          <input name="slug" value={f.slug} onChange={(e) => set("slug", e.target.value)} placeholder={t("slugHint")} className={input} />
        </label>
        <label className="space-y-1 text-sm">
          <span className="text-ink-2">{t("status")}</span>
          <select name="status" value={f.status} onChange={(e) => set("status", e.target.value)} className={input}>
            <option value="draft">{t("draft")}</option><option value="published">{t("published")}</option>
          </select>
        </label>
        <label className="space-y-1 text-sm">
          <span className="text-ink-2">{t("publishedAt")}</span>
          {/* giờ theo máy người soạn; gửi lên dạng ISO UTC (ô ẩn) để server không hiểu sai múi giờ */}
          <input type="hidden" name="published_at" value={f.published_at ?? ""} />
          <input type="datetime-local" value={toLocalInput(f.published_at)}
            onChange={(e) => set("published_at", e.target.value ? new Date(e.target.value).toISOString() : "")} className={input} />
        </label>
        <label className="space-y-1 text-sm md:col-span-3">
          <span className="text-ink-2">{t("tags")}</span>
          <input name="tags" value={Array.isArray(f.tags) ? f.tags.join(", ") : f.tags} onChange={(e) => setF((p) => ({ ...p, tags: e.target.value.split(",") }))}
            placeholder={t("tagsHint")} className={input} />
        </label>
      </div>

      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
          {(["vi", "en"] as const).map((l) => (
            <button type="button" key={l} onClick={() => setLang(l)} className={pill(l === lang)}>
              {l === "vi" ? "Tiếng Việt" : "English"}{!f[`title_${l}`] && <span className="ml-1 text-muted">·</span>}
            </button>
          ))}
          <span className="ml-auto flex gap-1">
            {(["write", "split", "preview"] as const).map((v) => (
              <button type="button" key={v} onClick={() => setView(v)} className={pill(v === view)}>{t(`view.${v}`)}</button>
            ))}
          </span>
        </div>
        <div className="space-y-3 p-4">
          <input value={f[`title_${lang}`]} onChange={(e) => set(`title_${lang}`, e.target.value)} placeholder={t("titlePh")}
            className="w-full bg-transparent text-2xl font-semibold outline-none placeholder:text-muted" />
          <textarea value={f[`summary_${lang}`]} onChange={(e) => set(`summary_${lang}`, e.target.value)} placeholder={t("summary")} rows={2}
            className={`${input} resize-y`} />
          <div className="flex flex-wrap gap-1">
            {TOOLS.map((x) => (
              <button type="button" key={x.k} title={t(`tool.${x.k}`)} aria-label={t(`tool.${x.k}`)} onClick={() => apply(x.wrap, x.ph)}
                className="min-w-9 rounded-md border border-line px-2 py-1 text-sm hover:border-accent">{x.label}</button>
            ))}
            <span className="ml-auto self-center text-xs text-muted">{t("words", { n: words(body) })} · Markdown</span>
          </div>
          <div className={`grid gap-4 ${view === "split" ? "lg:grid-cols-2" : ""}`}>
            {view !== "preview" && (
              <textarea ref={area} value={body} onChange={(e) => set(`body_${lang}`, e.target.value)} placeholder={t("bodyHint")}
                className={`${input} min-h-[460px] resize-y font-mono leading-relaxed`} spellCheck={false} />
            )}
            {view !== "write" && (
              <div className="min-h-[460px] rounded-lg border border-dashed border-line p-4">
                {body.trim() ? <Markdown>{body}</Markdown> : <p className="text-sm text-muted">{t("previewEmpty")}</p>}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={pending} className="rounded-lg px-4 py-2 font-medium text-white disabled:opacity-50" style={{ background: "var(--series-1)" }}>
          {pending ? t("saving") : t("save")}
        </button>
        {state.ok && <span className="text-sm" style={{ color: "var(--status-good)" }}>✓ {t("saved")}</span>}
        {state.error && <span className="text-sm" style={{ color: "var(--status-critical)" }}>✕ {t(`error.${state.error}`)}</span>}
        {post.id && f.status === "published" && (
          <a href={`/${locale}/blog/${f.slug}`} target="_blank" rel="noopener" className="text-sm text-accent hover:underline">{t("view.open")} ↗</a>
        )}
        {post.id && (
          <button type="submit" formAction={deletePost} formNoValidate
            onClick={(e) => { if (!confirm(t("confirmDelete"))) e.preventDefault(); }}
            className="ml-auto rounded-lg border px-3 py-2 text-sm" style={{ borderColor: "var(--status-critical)", color: "var(--status-critical)" }}>
            {t("delete")}
          </button>
        )}
      </div>
    </form>
  );
}
