from pathlib import Path


DB_PATH = Path(__file__).with_name("sequoia_v2.db")
TABLE_NAME = "stock_daily"
STOCK_INFO_TABLE = "stock_info"
WATCHLIST_TABLE = "stock_watchlist"
WATCHLIST_CATEGORY_TABLE = "stock_watchlist_category"
PAPER_ACCOUNT_TABLE = "paper_account"
PAPER_POSITION_TABLE = "paper_position"
PAPER_ORDER_TABLE = "paper_order"
AK_REFRESH_START_DATE = "2024-01-01"
COLUMNS = ("id", "symbol", "date", "open", "high", "low", "close", "volume", "turnover")
STRATEGIES = ("综合评分", "趋势强度", "动量突破", "量价配合", "均线多头")
STOCK_NAMES = {
    "000823": "超声电子",
}


def detect_asset_type(symbol: str) -> str:
    symbol = symbol.zfill(6)
    if symbol.startswith(("15", "16", "18", "50", "51", "52", "56", "58")):
        return "etf"
    return "stock"


def asset_type_label(asset_type: str) -> str:
    return "ETF" if asset_type == "etf" else "股票"
