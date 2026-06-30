import argparse
import csv
import sqlite3
from pathlib import Path


DEFAULT_DB = Path(__file__).with_name("sequoia_v2.db")
DEFAULT_TABLE = "stock_daily"


def connect_db(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        raise FileNotFoundError(f"数据库文件不存在: {db_path}")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def print_schema(conn: sqlite3.Connection, table: str) -> None:
    cursor = conn.cursor()
    tables = cursor.execute(
        "select name, type from sqlite_master where type in ('table', 'view') order by type, name"
    ).fetchall()

    print("数据库对象:")
    for row in tables:
        print(f"  {row['type']}: {row['name']}")

    print(f"\n{table} 字段:")
    for col in cursor.execute(f"pragma table_info({table})"):
        pk = " primary key" if col["pk"] else ""
        required = " not null" if col["notnull"] else ""
        print(f"  {col['name']} {col['type']}{required}{pk}")

    total = cursor.execute(f"select count(*) as total from {table}").fetchone()["total"]
    print(f"\n{table} 总行数: {total:,}")


def build_query(args: argparse.Namespace) -> tuple[str, list[object]]:
    sql = [
        f"select id, symbol, date, open, high, low, close, volume, turnover from {args.table}"
    ]
    where = []
    params: list[object] = []

    if args.symbol:
        where.append("symbol = ?")
        params.append(args.symbol)
    if args.start:
        where.append("date >= ?")
        params.append(args.start)
    if args.end:
        where.append("date <= ?")
        params.append(args.end)

    if where:
        sql.append("where " + " and ".join(where))

    sql.append("order by symbol, date")
    sql.append("limit ?")
    params.append(args.limit)
    return " ".join(sql), params


def fetch_rows(conn: sqlite3.Connection, args: argparse.Namespace) -> list[sqlite3.Row]:
    sql, params = build_query(args)
    return conn.execute(sql, params).fetchall()


def print_rows(rows: list[sqlite3.Row]) -> None:
    if not rows:
        print("没有查询到数据")
        return

    headers = rows[0].keys()
    print(",".join(headers))
    for row in rows:
        print(",".join("" if row[key] is None else str(row[key]) for key in headers))


def export_csv(rows: list[sqlite3.Row], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", newline="", encoding="utf-8-sig") as file:
        if not rows:
            file.write("")
            return

        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(dict(row) for row in rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="读取 sequoia_v2.db 中的 stock_daily 日线行情数据"
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite 数据库路径")
    parser.add_argument("--table", default=DEFAULT_TABLE, help="要读取的表名")
    parser.add_argument("--schema", action="store_true", help="打印数据库对象、字段和总行数")
    parser.add_argument("--symbol", help="股票代码，例如 600000")
    parser.add_argument("--start", help="开始日期，例如 2024-01-01")
    parser.add_argument("--end", help="结束日期，例如 2024-12-31")
    parser.add_argument("--limit", type=int, default=20, help="最多读取多少行")
    parser.add_argument("--output", type=Path, help="导出 CSV 文件路径")
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    with connect_db(args.db) as conn:
        if args.schema:
            print_schema(conn, args.table)
            return

        rows = fetch_rows(conn, args)
        if args.output:
            export_csv(rows, args.output)
            print(f"已导出 {len(rows)} 行到: {args.output}")
        else:
            print_rows(rows)


if __name__ == "__main__":
    main()
