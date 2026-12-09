import "server-only";
import { Pool, types } from "pg";

// numeric / bigint → number (giá trị trong dự án nhỏ hơn 2^53); date → chuỗi 'YYYY-MM-DD' (không lệch múi giờ)
types.setTypeParser(1700, (v) => parseFloat(v));
types.setTypeParser(20, (v) => parseInt(v, 10));
types.setTypeParser(1082, (v) => v);
// timestamptz / timestamp → chuỗi ISO UTC (cùng kiểu khai báo trong lib/queries.ts, JSON hóa được)
types.setTypeParser(1184, (v) => new Date(v.replace(" ", "T").replace(/([+-]\d\d)$/, "$1:00")).toISOString());
types.setTypeParser(1114, (v) => new Date(v.replace(" ", "T") + "Z").toISOString());

const g = globalThis as unknown as { __rfPool?: Pool };

/** Pool chỉ đọc (rf_reader), tối đa 3 kết nối; mọi phiên ở UTC. */
export const pool: Pool =
  g.__rfPool ??
  (g.__rfPool = new Pool({
    connectionString: process.env.RF_PG_READER_DSN,
    max: 3,
    idleTimeoutMillis: 30_000,
    statement_timeout: 15_000,
    options: "-c TimeZone=UTC",
  }));

export async function query<T>(sql: string, params: unknown[] = []): Promise<T[]> {
  const r = await pool.query(sql, params);
  return r.rows as T[];
}
