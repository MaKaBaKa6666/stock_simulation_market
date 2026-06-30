from datetime import datetime

from config import AK_REFRESH_START_DATE, detect_asset_type
from database import replace_stock_names, replace_stock_rows


def update_stock_from_akshare(symbol: str) -> dict[str, object]:
    symbol = symbol.zfill(6)
    start_date, end_date = akshare_date_range()
    stock_names = fetch_akshare_security_names()
    rows = fetch_akshare_rows(symbol)

    replace_stock_names(stock_names)
    if rows:
        replace_stock_rows(symbol, start_date, rows)

    return {
        "symbol": symbol,
        "asset_type": detect_asset_type(symbol),
        "stock_name_count": len(stock_names),
        "row_count": len(rows),
        "start_date": start_date,
        "end_date": end_date,
    }


def update_all_etfs_from_akshare(progress_callback=None) -> dict[str, object]:
    start_date, end_date = akshare_date_range()
    etf_names = fetch_akshare_etf_names()
    replace_stock_names(etf_names)

    total = len(etf_names)
    success_count = 0
    failed: list[dict[str, str]] = []
    row_count = 0

    for index, item in enumerate(etf_names, start=1):
        symbol = item["symbol"]
        name = item["name"]
        if progress_callback:
            progress_callback(index, total, symbol, name)

        try:
            rows = fetch_akshare_rows(symbol)
            if rows:
                replace_stock_rows(symbol, start_date, rows)
                row_count += len(rows)
            success_count += 1
        except Exception as exc:
            failed.append({"symbol": symbol, "name": name, "error": str(exc)})

    return {
        "total": total,
        "success_count": success_count,
        "failed_count": len(failed),
        "row_count": row_count,
        "failed": failed,
        "start_date": start_date,
        "end_date": end_date,
    }


def update_all_stocks_from_akshare(progress_callback=None) -> dict[str, object]:
    start_date, end_date = akshare_date_range()
    stock_names = fetch_akshare_stock_names()
    replace_stock_names(stock_names)

    total = len(stock_names)
    success_count = 0
    failed: list[dict[str, str]] = []
    row_count = 0

    for index, item in enumerate(stock_names, start=1):
        symbol = item["symbol"]
        name = item["name"]
        if progress_callback:
            progress_callback(index, total, symbol, name)

        try:
            rows = fetch_akshare_rows(symbol)
            if rows:
                replace_stock_rows(symbol, start_date, rows)
                row_count += len(rows)
            success_count += 1
        except Exception as exc:
            failed.append({"symbol": symbol, "name": name, "error": str(exc)})

    return {
        "total": total,
        "success_count": success_count,
        "failed_count": len(failed),
        "row_count": row_count,
        "failed": failed,
        "start_date": start_date,
        "end_date": end_date,
    }


def fetch_akshare_rows(symbol: str) -> list[dict[str, object]]:
    import akshare as ak

    symbol = symbol.zfill(6)
    start_date, end_date = akshare_date_range()
    if start_date > end_date:
        return []

    if detect_asset_type(symbol) == "etf":
        frame = ak.fund_etf_hist_em(
            symbol=symbol,
            period="daily",
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
            adjust="qfq",
        )
    else:
        frame = ak.stock_zh_a_hist(
            symbol=symbol,
            period="daily",
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
            adjust="qfq",
        )
    if frame is None or frame.empty:
        return []

    return normalize_akshare_frame(symbol, frame)


def fetch_akshare_security_names() -> list[dict[str, str]]:
    names = fetch_akshare_stock_names()
    names.extend(fetch_akshare_etf_names())
    deduped = {row["symbol"]: row for row in names}
    return list(deduped.values())


def fetch_akshare_stock_names() -> list[dict[str, str]]:
    import akshare as ak

    frame = ak.stock_info_a_code_name()
    if frame is None or frame.empty:
        return []

    code_column = find_column(frame, ("code", "代码"))
    name_column = find_column(frame, ("name", "名称"))
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    names: list[dict[str, str]] = []
    for item in frame.to_dict("records"):
        symbol = str(item[code_column]).zfill(6)
        name = str(item[name_column]).strip()
        if symbol and name:
            names.append({"symbol": symbol, "name": name, "updated_at": updated_at})
    return names


def fetch_akshare_etf_names() -> list[dict[str, str]]:
    import akshare as ak

    frame = ak.fund_etf_spot_em()
    if frame is None or frame.empty:
        return []

    code_column = find_column(frame, ("代码", "code"))
    name_column = find_column(frame, ("名称", "name"))
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    names: list[dict[str, str]] = []
    for item in frame.to_dict("records"):
        symbol = str(item[code_column]).zfill(6)
        name = str(item[name_column]).strip()
        if symbol and name:
            names.append({"symbol": symbol, "name": name, "updated_at": updated_at})
    return names


def akshare_date_range() -> tuple[datetime, datetime]:
    start_date = datetime.strptime(AK_REFRESH_START_DATE, "%Y-%m-%d")
    return start_date, datetime.today()


def normalize_akshare_frame(symbol: str, frame: object) -> list[dict[str, object]]:
    column_map = {
        "date": find_column(frame, ("日期", "date")),
        "open": find_column(frame, ("开盘", "open")),
        "high": find_column(frame, ("最高", "high")),
        "low": find_column(frame, ("最低", "low")),
        "close": find_column(frame, ("收盘", "close")),
        "volume": find_column(frame, ("成交量", "volume")),
        "turnover": find_column(frame, ("成交额", "turnover", "amount")),
    }

    rows: list[dict[str, object]] = []
    for item in frame.to_dict("records"):
        date_value = item[column_map["date"]]
        date_text = str(date_value)[:10]
        if "/" in date_text:
            date_text = datetime.strptime(date_text, "%Y/%m/%d").strftime("%Y-%m-%d")

        # AKShare 的 A 股成交量通常以“手”为单位，数据库中按“股”保存。
        volume = float(item[column_map["volume"]]) * 100
        rows.append(
            {
                "symbol": symbol,
                "date": date_text,
                "open": float(item[column_map["open"]]),
                "high": float(item[column_map["high"]]),
                "low": float(item[column_map["low"]]),
                "close": float(item[column_map["close"]]),
                "volume": volume,
                "turnover": float(item[column_map["turnover"]]),
            }
        )

    return rows


def find_column(frame: object, candidates: tuple[str, ...]) -> str:
    columns = list(frame.columns)
    for candidate in candidates:
        if candidate in columns:
            return candidate
    raise KeyError(f"AKShare 返回数据缺少字段: {', '.join(candidates)}")
