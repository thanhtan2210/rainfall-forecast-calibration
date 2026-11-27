/** Tìm trạm theo khu (lib/mystations.ts) — không cần Postgres. */
import { expect, test } from "@playwright/test";
import { norm, searchStations } from "@/lib/mystations";

const L = [
  { station_id: "S50", station_name: "Clementi Road" },
  { station_id: "S44", station_name: "Nanyang Avenue" },
  { station_id: "S107", station_name: "East Coast Parkway" },
  { station_id: "S24", station_name: "Upper Changi Road North" },
  { station_id: "S06", station_name: "Paya Lebar" },
  { station_id: "S08", station_name: "Changi" },
];

test("bỏ dấu, viết thường", () => expect(norm("  Đường Phố  ")).toBe("đuong pho"));

test("tìm theo khu, theo mã, nhiều từ", () => {
  expect(searchStations(L, "changi").map((s) => s.station_id)).toEqual(["S08", "S24"]);   // khớp đầu tên xếp trước
  expect(searchStations(L, "s06")[0].station_id).toBe("S06");
  expect(searchStations(L, "coast east").map((s) => s.station_id)).toEqual(["S107"]);
  expect(searchStations(L, "   ")).toEqual([]);
  expect(searchStations(L, "zzz")).toEqual([]);
});
