import sqlite3
import time
from datetime import datetime

from config import (
    COLUMNS,
    DB_PATH,
    PAPER_ACCOUNT_TABLE,
    PAPER_ORDER_TABLE,
    PAPER_POSITION_TABLE,
    STOCK_INFO_TABLE,
    TABLE_NAME,
    WATCHLIST_CATEGORY_TABLE,
    WATCHLIST_TABLE,
    asset_type_label,
    detect_asset_type,
)


def connect_db() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"找不到数据库文件: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH, timeout=2)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma busy_timeout = 2000")
    return conn


def ensure_stock_info_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"""
        create table if not exists {STOCK_INFO_TABLE} (
            symbol text primary key,
            name text not null,
            updated_at text not null
        )
        """
    )


def ensure_watchlist_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"""
        create table if not exists {WATCHLIST_CATEGORY_TABLE} (
            name text primary key,
            created_at text not null
        )
        """
    )
    conn.execute(
        f"""
        insert into {WATCHLIST_CATEGORY_TABLE} (name, created_at)
        values ('默认', ?)
        on conflict(name) do nothing
        """,
        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
    )
    conn.execute(
        f"""
        create table if not exists {WATCHLIST_TABLE} (
            symbol text primary key,
            added_at text not null,
            category text not null default '默认'
        )
        """
    )
    columns = {row["name"] for row in conn.execute(f"pragma table_info({WATCHLIST_TABLE})").fetchall()}
    if "category" not in columns:
        conn.execute(f"alter table {WATCHLIST_TABLE} add column category text not null default '默认'")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    categories = conn.execute(
        f"select distinct coalesce(category, '默认') as category from {WATCHLIST_TABLE}"
    ).fetchall()
    conn.executemany(
        f"""
        insert or ignore into {WATCHLIST_CATEGORY_TABLE} (name, created_at)
        values (?, ?)
        """,
        [(str(row["category"]), now) for row in categories],
    )


def ensure_paper_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"""
        create table if not exists {PAPER_ACCOUNT_TABLE} (
            id integer primary key check (id = 1),
            initial_cash real not null,
            cash real not null,
            updated_at text not null
        )
        """
    )
    conn.execute(
        f"""
        create table if not exists {PAPER_POSITION_TABLE} (
            symbol text primary key,
            quantity integer not null,
            avg_cost real not null,
            updated_at text not null
        )
        """
    )
    conn.execute(
        f"""
        create table if not exists {PAPER_ORDER_TABLE} (
            id integer primary key autoincrement,
            symbol text not null,
            side text not null,
            quantity integer not null,
            price real not null,
            amount real not null,
            created_at text not null
        )
        """
    )
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        f"""
        insert into {PAPER_ACCOUNT_TABLE} (id, initial_cash, cash, updated_at)
        values (1, 1000000, 1000000, ?)
        on conflict(id) do nothing
        """,
        (now,),
    )


def initialize_database() -> None:
    last_error: sqlite3.OperationalError | None = None
    for _ in range(3):
        try:
            with connect_db() as conn:
                ensure_stock_info_table(conn)
                ensure_watchlist_table(conn)
                ensure_paper_tables(conn)
                conn.commit()
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            last_error = exc
            time.sleep(0.2)

    if last_error is not None:
        raise last_error


def fetch_stock_rows(symbol: str) -> list[dict[str, object]]:
    sql = f"select {', '.join(COLUMNS)} from {TABLE_NAME}"
    params: list[object] = []
    if symbol:
        sql += " where symbol = ?"
        params.append(symbol.zfill(6))
    sql += " order by date"

    with connect_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def fetch_stock_list(keyword: str = "", asset_type: str = "all") -> list[dict[str, object]]:
    params: list[object] = []
    where = ""
    if keyword:
        where = "where latest.symbol like ? or coalesce(i.name, '') like ?"
        like = f"%{keyword}%"
        params.extend([like, like])

    with connect_db() as conn:
        ensure_stock_info_table(conn)
        rows = conn.execute(
            f"""
            with latest as (
                select symbol, max(date) as latest_date, count(*) as count
                from {TABLE_NAME}
                group by symbol
            )
            select
                latest.symbol,
                coalesce(i.name, latest.symbol) as name,
                latest.latest_date,
                s.close,
                latest.count
            from latest
            join {TABLE_NAME} s
                on s.symbol = latest.symbol and s.date = latest.latest_date
            left join {STOCK_INFO_TABLE} i on i.symbol = latest.symbol
            {where}
            order by latest.symbol
            """,
            params,
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["asset_type"] = detect_asset_type(str(item["symbol"]))
        item["asset_type_label"] = asset_type_label(str(item["asset_type"]))
        if asset_type == "all" or item["asset_type"] == asset_type:
            result.append(item)
    return result


def fetch_watchlist(category: str | None = None) -> list[dict[str, object]]:
    category_filter = category if category and category != "全部" else None
    with connect_db() as conn:
        ensure_watchlist_table(conn)
        ensure_stock_info_table(conn)
        params: list[object] = []
        where = ""
        if category_filter is not None:
            where = "where coalesce(w.category, '默认') = ?"
            params.append(category_filter)
        rows = conn.execute(
            f"""
            with wl as (
                select
                    w.symbol,
                    coalesce(i.name, w.symbol) as name,
                    w.added_at,
                    coalesce(w.category, '默认') as category
                from {WATCHLIST_TABLE} w
                left join {STOCK_INFO_TABLE} i on i.symbol = w.symbol
                {where}
            )
            select
                wl.symbol,
                wl.name,
                wl.added_at,
                wl.category,
                latest.date as latest_date,
                latest.close as close,
                case
                    when prev.close is null or prev.close = 0 or latest.close is null then null
                    else (latest.close - prev.close) * 100.0 / prev.close
                end as change_pct
            from wl
            left join {TABLE_NAME} latest
                on latest.id = (
                    select s1.id
                    from {TABLE_NAME} s1
                    where s1.symbol = wl.symbol
                    order by s1.date desc, s1.id desc
                    limit 1
                )
            left join {TABLE_NAME} prev
                on prev.id = (
                    select s2.id
                    from {TABLE_NAME} s2
                    where s2.symbol = wl.symbol
                    order by s2.date desc, s2.id desc
                    limit 1 offset 1
                )
            order by wl.category, wl.added_at desc
            """,
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def fetch_watchlist_categories() -> list[str]:
    with connect_db() as conn:
        ensure_watchlist_table(conn)
        rows = conn.execute(
            f"""
            select name
            from {WATCHLIST_CATEGORY_TABLE}
            order by case when name = '默认' then 0 else 1 end, name
            """
        ).fetchall()
    categories = [str(row["name"]) for row in rows]
    return categories or ["默认"]


def create_watchlist_category(category: str) -> None:
    category = category.strip()
    if not category:
        raise ValueError("分类名称不能为空")
    with connect_db() as conn:
        ensure_watchlist_table(conn)
        conn.execute(
            f"""
            insert into {WATCHLIST_CATEGORY_TABLE} (name, created_at)
            values (?, ?)
            on conflict(name) do nothing
            """,
            (category, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()


def delete_watchlist_category(category: str) -> None:
    category = category.strip()
    if not category or category == "默认":
        raise ValueError("默认分类不能删除")
    with connect_db() as conn:
        ensure_watchlist_table(conn)
        count = conn.execute(
            f"select count(*) as count from {WATCHLIST_TABLE} where category = ?",
            (category,),
        ).fetchone()
        if count is not None and int(count["count"]) > 0:
            raise ValueError("分类中还有自选股，先移动或删除后再删除分类")
        conn.execute(f"delete from {WATCHLIST_CATEGORY_TABLE} where name = ?", (category,))
        conn.commit()


def add_watchlist_symbol(symbol: str) -> None:
    with connect_db() as conn:
        ensure_watchlist_table(conn)
        conn.execute(
            f"""
            insert into {WATCHLIST_TABLE} (symbol, added_at, category)
            values (?, ?, '默认')
            on conflict(symbol) do update set added_at = excluded.added_at
            """,
            (symbol.zfill(6), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()


def update_watchlist_category(symbol: str, category: str) -> None:
    category = category.strip() or "默认"
    with connect_db() as conn:
        ensure_watchlist_table(conn)
        conn.execute(
            f"""
            insert into {WATCHLIST_CATEGORY_TABLE} (name, created_at)
            values (?, ?)
            on conflict(name) do nothing
            """,
            (category, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.execute(
            f"update {WATCHLIST_TABLE} set category = ? where symbol = ?",
            (category, symbol.zfill(6)),
        )
        conn.commit()


def rename_watchlist_category(old_name: str, new_name: str) -> None:
    old_name = old_name.strip()
    new_name = new_name.strip()
    if not old_name or old_name == "全部":
        raise ValueError("请选择要重命名的分类")
    if old_name == "默认":
        raise ValueError("默认分类不能重命名")
    if not new_name:
        raise ValueError("新分类名称不能为空")
    if new_name == "全部":
        raise ValueError("分类名称不能使用“全部”")

    with connect_db() as conn:
        ensure_watchlist_table(conn)
        exists = conn.execute(
            f"select name from {WATCHLIST_CATEGORY_TABLE} where name = ?",
            (new_name,),
        ).fetchone()
        if exists is not None:
            raise ValueError("目标分类名已存在")
        row = conn.execute(
            f"select name from {WATCHLIST_CATEGORY_TABLE} where name = ?",
            (old_name,),
        ).fetchone()
        if row is None:
            raise ValueError("原分类不存在")
        conn.execute(
            f"update {WATCHLIST_CATEGORY_TABLE} set name = ? where name = ?",
            (new_name, old_name),
        )
        conn.execute(
            f"update {WATCHLIST_TABLE} set category = ? where category = ?",
            (new_name, old_name),
        )
        conn.commit()


def remove_watchlist_symbol(symbol: str) -> None:
    with connect_db() as conn:
        ensure_watchlist_table(conn)
        conn.execute(f"delete from {WATCHLIST_TABLE} where symbol = ?", (symbol,))
        conn.commit()


def lookup_stock_name(symbol: str) -> str | None:
    with connect_db() as conn:
        ensure_stock_info_table(conn)
        row = conn.execute(
            f"select name from {STOCK_INFO_TABLE} where symbol = ?",
            (symbol.zfill(6),),
        ).fetchone()
    return str(row["name"]) if row else None


def replace_stock_rows(symbol: str, start_date: datetime, rows: list[dict[str, object]]) -> None:
    with connect_db() as conn:
        conn.execute(
            f"delete from {TABLE_NAME} where symbol = ? and date >= ?",
            (symbol, start_date.strftime("%Y-%m-%d")),
        )
        conn.executemany(
            f"""
            insert into {TABLE_NAME}
                (symbol, date, open, high, low, close, volume, turnover)
            values
                (:symbol, :date, :open, :high, :low, :close, :volume, :turnover)
            """,
            rows,
        )
        conn.commit()


def replace_stock_names(rows: list[dict[str, str]]) -> None:
    if not rows:
        return

    with connect_db() as conn:
        ensure_stock_info_table(conn)
        conn.executemany(
            f"""
            insert into {STOCK_INFO_TABLE} (symbol, name, updated_at)
            values (:symbol, :name, :updated_at)
            on conflict(symbol) do update set
                name = excluded.name,
                updated_at = excluded.updated_at
            """,
            rows,
        )
        conn.commit()
