-- Bài viết (blog) của web: bài tự động (rainfall.batch.build_blog_posts) và bài viết tay (trình soạn /admin/posts).
-- Chạy lại được (rainfall.serving.sync_postgres chạy file này cùng sql/web.sql, bằng rf_writer — chủ schema).
-- Quyền: rf_reader chỉ đọc; rf_blog (web, trình soạn) chỉ đọc / ghi bảng blog.post — không chạm schema khác.
CREATE SCHEMA IF NOT EXISTS blog;

CREATE TABLE IF NOT EXISTS blog.post (
    id           bigserial PRIMARY KEY,
    slug         text NOT NULL UNIQUE,                 -- đường dẫn /blog/<slug>
    kind         text NOT NULL,                        -- 'note' (viết tay) | 'weekly' | 'monthly' | 'event' | 'outlook'
    status       text NOT NULL DEFAULT 'draft',        -- 'draft' | 'published'
    title_vi     text NOT NULL DEFAULT '',
    title_en     text NOT NULL DEFAULT '',
    summary_vi   text NOT NULL DEFAULT '',
    summary_en   text NOT NULL DEFAULT '',
    body_vi      text NOT NULL DEFAULT '',             -- Markdown (GFM), không HTML thô
    body_en      text NOT NULL DEFAULT '',
    tags         text[] NOT NULL DEFAULT '{}',
    data         jsonb,                                -- số liệu cho biểu đồ của bài tự động
    auto         boolean NOT NULL DEFAULT false,       -- do build_blog_posts tạo
    edited       boolean NOT NULL DEFAULT false,       -- đã sửa tay → build_blog_posts không ghi đè
    published_at timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (kind IN ('note', 'weekly', 'monthly', 'event', 'outlook')),
    CHECK (status IN ('draft', 'published'))
);
-- bảng đã tạo trước khi có 'outlook' (nhận định dự báo hằng ngày): thay ràng buộc tên mặc định
ALTER TABLE blog.post DROP CONSTRAINT IF EXISTS post_kind_check;
ALTER TABLE blog.post ADD CONSTRAINT post_kind_check CHECK (kind IN ('note', 'weekly', 'monthly', 'event', 'outlook'));
CREATE INDEX IF NOT EXISTS post_published ON blog.post (status, published_at DESC);

GRANT USAGE ON SCHEMA blog TO rf_reader;
GRANT SELECT ON blog.post TO rf_reader;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rf_blog') THEN
    GRANT USAGE ON SCHEMA blog TO rf_blog;
    GRANT SELECT, INSERT, UPDATE, DELETE ON blog.post TO rf_blog;
    GRANT USAGE, SELECT ON SEQUENCE blog.post_id_seq TO rf_blog;
  END IF;
END $$;
