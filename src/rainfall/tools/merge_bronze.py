"""Gộp bronze Parquet từ máy khác (thư mục hoặc file .zip) vào data/bronze, KHÔNG ghi đè file đã có.

File chưa có thì chép; file đã có thì giữ bản tại chỗ và so nội dung với bản nguồn theo khóa của bảng:
  fcst_nwp  (model, cell_id, variable, event_time, previous_day)
  obs_rain  (station_id, event_time)
In số file chép mới / giữ (giống byte, khác byte), số khóa chỉ ở một phía và số giá trị khác theo từng cột (bỏ qua cột
ghi nhận lần tải: ingest_time, fetch_id, producer_mode). Zip tạo trên Windows dùng "\\" làm dấu phân cách; đường dẫn được
đổi sang "/" và mục có ".." hoặc đường dẫn tuyệt đối bị từ chối. Zip được giải nén vào logs/_unzip_<tên> rồi xóa.

  python -m rainfall.tools.merge_bronze fcst_nwp.zip                        # zip chứa fcst_nwp/model=…/…
  python -m rainfall.tools.merge_bronze <thư mục>/fcst_nwp --dst data/bronze/fcst_nwp
  python -m rainfall.tools.merge_bronze obs_rain.zip --dry-run               # chỉ đếm, không chép
Sau khi gộp: python -m rainfall.batch.bronze_stats openmeteo | nea (đủ ngày, 0 trùng khóa).
"""
import argparse
import filecmp
import io
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath

import duckdb

from rainfall.common.paths import ROOT

KEYS = {"fcst_nwp": ["model", "cell_id", "variable", "event_time", "previous_day"],
        "obs_rain": ["station_id", "event_time"]}
META_COLS = {"ingest_time", "fetch_id", "producer_mode"}


def extract_zip(zpath: Path, out: Path) -> None:
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            name = PurePosixPath(info.filename.replace("\\", "/"))
            if name.is_absolute() or ".." in name.parts:
                raise ValueError(f"mục không an toàn trong zip: {info.filename!r}")
            target = out.joinpath(*name.parts)
            if info.filename.endswith(("/", "\\")):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def find_table_dir(base: Path) -> tuple[Path, str]:
    """Thư mục bảng (fcst_nwp hoặc obs_rain) trong base, hoặc chính base."""
    for t in KEYS:
        if base.name == t:
            return base, t
        cand = [p for p in base.rglob(t) if p.is_dir()]
        if cand:
            return min(cand, key=lambda p: len(p.parts)), t
    raise SystemExit(f"LỖI: không thấy thư mục fcst_nwp/ hoặc obs_rain/ trong {base}")


def compare(kept_diff: list[tuple[Path, Path]], table: str) -> None:
    key = KEYS[table]
    a = [str(d) for d, _ in kept_diff]
    b = [str(s) for _, s in kept_diff]
    con = duckdb.connect()
    con.execute(f"CREATE VIEW x AS SELECT * FROM read_parquet({a}, union_by_name = true)")
    con.execute(f"CREATE VIEW y AS SELECT * FROM read_parquet({b}, union_by_name = true)")
    types = {r[0]: r[1] for r in con.execute("DESCRIBE x").fetchall()}   # tên cột → kiểu
    vals = [c for c in types if c not in key and c not in META_COLS]
    k = ", ".join(key)
    only = con.execute(f"""SELECT (SELECT count(*) FROM (SELECT {k} FROM x EXCEPT SELECT {k} FROM y)),
                                  (SELECT count(*) FROM (SELECT {k} FROM y EXCEPT SELECT {k} FROM x))""").fetchall()[0]
    print(f"   khóa chỉ ở bản tại chỗ {only[0]:,}, chỉ ở bản nguồn {only[1]:,}")
    diff = ", ".join(f"count(*) FILTER (WHERE x.{c} IS DISTINCT FROM y.{c})" for c in vals)
    row = con.execute(f"SELECT count(*), {diff} FROM x JOIN y USING ({k})").fetchall()[0]
    print(f"   {row[0]:,} khóa chung; cột có giá trị khác: "
          + (", ".join(f"{c} {n:,}" for c, n in zip(vals, row[1:]) if n) or "không"))
    num = [c for c in vals if types[c] in ("DOUBLE", "FLOAT")]
    for c in num:
        if table == "fcst_nwp":
            per = con.execute(f"""SELECT variable, max(abs(x.{c} - y.{c})) FROM x JOIN y USING ({k})
                                  WHERE x.{c} IS DISTINCT FROM y.{c} GROUP BY 1 ORDER BY 1""").fetchall()
        else:
            per = con.execute(f"SELECT '{c}', max(abs(x.{c} - y.{c})) FROM x JOIN y USING ({k}) "
                              f"WHERE x.{c} IS DISTINCT FROM y.{c}").fetchall()
        for name, m in per:
            if m is not None:
                print(f"     {c} ({name}): lệch lớn nhất {m:.3g}")


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", help="file .zip hoặc thư mục chứa bảng bronze (fcst_nwp/ hoặc obs_rain/)")
    ap.add_argument("--dst", help="thư mục bảng đích (mặc định data/bronze/<bảng>)")
    ap.add_argument("--dry-run", action="store_true", help="chỉ đếm và so, không chép")
    args = ap.parse_args()
    src = Path(args.src)
    tmp = None
    if src.suffix.lower() == ".zip":
        tmp = ROOT / "logs" / f"_unzip_{src.stem}"
        shutil.rmtree(tmp, ignore_errors=True)
        extract_zip(src, tmp)
        src = tmp
    try:
        sdir, table = find_table_dir(src)
        dst = Path(args.dst) if args.dst else ROOT / "data/bronze" / table
        new: list[Path] = []
        same: list[Path] = []
        diff: list[tuple[Path, Path]] = []
        for f in sorted(sdir.rglob("*.parquet")):
            t = dst / f.relative_to(sdir)
            if t.exists():
                if filecmp.cmp(f, t, shallow=False):
                    same.append(f)
                else:
                    diff.append((t, f))
                continue
            new.append(f)
            if not args.dry_run:
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)
        print(f"{table}: {'sẽ chép' if args.dry_run else 'chép mới'} {len(new)}, giữ bản tại chỗ {len(same) + len(diff)} "
              f"(giống byte {len(same)}, khác byte {len(diff)}) → {dst}")
        if diff:
            compare(diff, table)
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
