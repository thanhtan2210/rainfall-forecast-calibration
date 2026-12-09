import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Markdown (GFM) cho bài viết: không cho HTML thô (react-markdown mặc định bỏ), liên kết ngoài mở tab mới. */
export default function Markdown({ children }: { children: string }) {
  return (
    <div className="prose-rf">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children: c }) => {
            const ext = /^https?:\/\//.test(href ?? "");
            return <a href={href} {...(ext ? { target: "_blank", rel: "noopener noreferrer" } : {})}>{c}</a>;
          },
          // eslint-disable-next-line @next/next/no-img-element
          img: ({ src, alt }) => <img src={typeof src === "string" ? src : undefined} alt={alt ?? ""} loading="lazy" />,
        }}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
