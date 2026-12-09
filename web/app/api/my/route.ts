import { myStations } from "@/lib/queries";

export const dynamic = "force-dynamic";

/** Số liệu cho khối "Trạm của tôi": ?ids=S06,S24 (tối đa 3 mã dạng chữ-số). */
export async function GET(req: Request) {
  const ids = (new URL(req.url).searchParams.get("ids") ?? "").split(",").map((s) => s.trim().toUpperCase())
    .filter((s) => /^[A-Z0-9]{1,8}$/.test(s)).slice(0, 3);
  const rows = ids.length ? await myStations(ids) : [];
  return Response.json(rows, { headers: { "Cache-Control": "no-store" } });
}
