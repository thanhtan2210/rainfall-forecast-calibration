import AdminNav from "@/components/admin/AdminNav";

export const dynamic = "force-dynamic"; // trang nội bộ: luôn đọc số liệu mới, không cache

/** Khung trang nội bộ (/admin/*, Basic Auth ở middleware.ts): thanh bên + nội dung. */
export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[13rem_minmax(0,1fr)]">
      <aside className="min-w-0"><AdminNav /></aside>
      <div className="min-w-0">{children}</div>
    </div>
  );
}
