from datetime import datetime

from config import PAPER_ACCOUNT_TABLE, PAPER_ORDER_TABLE, PAPER_POSITION_TABLE
from database import connect_db, fetch_stock_rows, lookup_stock_name


def get_latest_price(symbol: str) -> float:
    rows = fetch_stock_rows(symbol)
    if not rows:
        raise ValueError(f"No market data found for {symbol}")
    return float(rows[-1]["close"])


def get_account_overview() -> dict[str, object]:
    with connect_db() as conn:
        account = conn.execute(f"select * from {PAPER_ACCOUNT_TABLE} where id = 1").fetchone()
        positions = conn.execute(f"select * from {PAPER_POSITION_TABLE} order by symbol").fetchall()
        orders = conn.execute(f"select * from {PAPER_ORDER_TABLE} order by id desc limit 100").fetchall()

    positions_data = []
    market_value = 0.0
    for row in positions:
        item = dict(row)
        price_rows = fetch_stock_rows(str(item["symbol"]))
        if not price_rows:
            continue
        latest_date = str(price_rows[-1]["date"])
        position_update_date = str(item.get("updated_at", ""))[:10]
        latest_price = float(price_rows[-1]["close"])
        prev_close = float(price_rows[-2]["close"]) if len(price_rows) >= 2 else latest_price
        quantity = int(item["quantity"])
        avg_cost = float(item["avg_cost"])
        item["latest_price"] = latest_price
        item["latest_date"] = latest_date
        item["prev_close"] = prev_close
        item["market_value"] = latest_price * quantity
        item["profit"] = (latest_price - avg_cost) * quantity
        item["profit_rate"] = ((latest_price - avg_cost) / avg_cost * 100.0) if avg_cost else 0.0
        if position_update_date and position_update_date >= latest_date:
            item["daily_profit"] = 0.0
            item["daily_profit_rate"] = 0.0
        else:
            item["daily_profit"] = (latest_price - prev_close) * quantity
            item["daily_profit_rate"] = ((latest_price - prev_close) / prev_close * 100.0) if prev_close else 0.0
        item["name"] = lookup_stock_name(str(item["symbol"])) or str(item["symbol"])
        market_value += item["market_value"]
        positions_data.append(item)

    cash = float(account["cash"]) if account else 0.0
    initial_cash = float(account["initial_cash"]) if account else 0.0
    total_assets = cash + market_value
    total_profit = total_assets - initial_cash

    return {
        "cash": cash,
        "initial_cash": initial_cash,
        "market_value": market_value,
        "total_assets": total_assets,
        "total_profit": total_profit,
        "positions": positions_data,
        "orders": [dict(row) for row in orders],
    }


def get_profit_calendar() -> list[dict[str, object]]:
    with connect_db() as conn:
        account = conn.execute(f"select * from {PAPER_ACCOUNT_TABLE} where id = 1").fetchone()
        orders = conn.execute(f"select * from {PAPER_ORDER_TABLE} order by created_at asc, id asc").fetchall()

    if account is None:
        return []

    initial_cash = float(account["initial_cash"])
    cash = initial_cash
    positions: dict[str, dict[str, float]] = {}
    dates = sorted({str(order["created_at"])[:10] for order in orders})
    if not dates:
        return []

    rows: list[dict[str, object]] = []
    for trade_date in dates:
        realized_profit = 0.0
        buy_amount = 0.0
        sell_amount = 0.0
        for order in orders:
            if str(order["created_at"])[:10] != trade_date:
                continue
            symbol = str(order["symbol"])
            side = str(order["side"])
            quantity = int(order["quantity"])
            price = float(order["price"])
            amount = float(order["amount"])
            position = positions.get(symbol, {"quantity": 0, "avg_cost": 0.0})

            if side == "buy":
                buy_amount += amount
                cash -= amount
                old_qty = int(position["quantity"])
                old_cost = float(position["avg_cost"])
                new_qty = old_qty + quantity
                new_cost = (old_qty * old_cost + amount) / new_qty
                positions[symbol] = {"quantity": new_qty, "avg_cost": new_cost}
            elif side == "sell":
                sell_amount += amount
                cash += amount
                old_qty = int(position["quantity"])
                old_cost = float(position["avg_cost"])
                realized_profit += (price - old_cost) * quantity
                remaining = old_qty - quantity
                if remaining <= 0:
                    positions.pop(symbol, None)
                else:
                    positions[symbol] = {"quantity": remaining, "avg_cost": old_cost}

        market_value = 0.0
        floating_profit = 0.0
        day_profit = 0.0
        for symbol, position in positions.items():
            close_price = _close_on_or_before(symbol, trade_date)
            if close_price is None:
                close_price = get_latest_price(symbol)
            prev_close = _previous_close_before(symbol, trade_date)
            if prev_close is None:
                prev_close = close_price
            quantity = int(position["quantity"])
            avg_cost = float(position["avg_cost"])
            market_value += close_price * quantity
            floating_profit += (close_price - avg_cost) * quantity
            # Keep the calendar's daily profit consistent with the position table.
            # Positions changed on the same date use 0 daily profit, matching get_account_overview().
            if _position_changed_on_date(orders, symbol, trade_date):
                continue
            day_profit += (close_price - prev_close) * quantity

        total_assets = cash + market_value
        rows.append(
            {
                "date": trade_date,
                "buy_amount": buy_amount,
                "sell_amount": sell_amount,
                "realized_profit": realized_profit,
                "floating_profit": floating_profit,
                "day_profit": day_profit,
                "total_assets": total_assets,
            }
        )
    _merge_current_position_daily_profit(rows)
    return list(reversed(rows))


def _merge_current_position_daily_profit(rows: list[dict[str, object]]) -> None:
    overview = get_account_overview()
    positions = overview.get("positions", [])
    if not positions:
        return

    latest_date = max(str(row.get("latest_date") or _latest_market_date(str(row["symbol"])) or "") for row in positions)
    if not latest_date:
        return

    day_profit = sum(float(row["daily_profit"]) for row in positions)
    floating_profit = sum(float(row["profit"]) for row in positions)
    existing = next((row for row in rows if str(row["date"]) == latest_date), None)
    if existing is None:
        rows.append(
            {
                "date": latest_date,
                "buy_amount": 0.0,
                "sell_amount": 0.0,
                "realized_profit": 0.0,
                "floating_profit": floating_profit,
                "day_profit": day_profit,
                "total_assets": float(overview["total_assets"]),
            }
        )
        return

    existing["floating_profit"] = floating_profit
    existing["day_profit"] = day_profit
    existing["total_assets"] = float(overview["total_assets"])


def _latest_market_date(symbol: str) -> str | None:
    rows = fetch_stock_rows(symbol)
    return str(rows[-1]["date"]) if rows else None


def _close_on_or_before(symbol: str, date_text: str) -> float | None:
    rows = fetch_stock_rows(symbol)
    close_price: float | None = None
    for row in rows:
        if str(row["date"]) <= date_text:
            close_price = float(row["close"])
        else:
            break
    return close_price


def _previous_close_before(symbol: str, date_text: str) -> float | None:
    rows = fetch_stock_rows(symbol)
    previous: float | None = None
    for row in rows:
        row_date = str(row["date"])
        if row_date < date_text:
            previous = float(row["close"])
        elif row_date >= date_text:
            break
    return previous


def _position_changed_on_date(orders: list[object], symbol: str, date_text: str) -> bool:
    return any(str(order["symbol"]) == symbol and str(order["created_at"])[:10] == date_text for order in orders)


def set_initial_cash(amount: float) -> None:
    if amount <= 0:
        raise ValueError("Initial cash must be greater than 0")

    with connect_db() as conn:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            f"update {PAPER_ACCOUNT_TABLE} set initial_cash = ?, cash = ?, updated_at = ? where id = 1",
            (amount, amount, now),
        )
        conn.execute(f"delete from {PAPER_POSITION_TABLE}")
        conn.execute(f"delete from {PAPER_ORDER_TABLE}")
        conn.execute("delete from sqlite_sequence where name = ?", (PAPER_ORDER_TABLE,))
        conn.commit()


def delete_order(order_id: int) -> None:
    with connect_db() as conn:
        row = conn.execute(f"select id from {PAPER_ORDER_TABLE} where id = ?", (order_id,)).fetchone()
        if row is None:
            raise ValueError("Order record does not exist")
        conn.execute(f"delete from {PAPER_ORDER_TABLE} where id = ?", (order_id,))
        count_row = conn.execute(f"select count(*) as count from {PAPER_ORDER_TABLE}").fetchone()
        if count_row is not None and int(count_row["count"]) == 0:
            conn.execute("delete from sqlite_sequence where name = ?", (PAPER_ORDER_TABLE,))
        conn.commit()

    _rebuild_account_from_orders()


def place_order(symbol: str, side: str, quantity: int, price: float | None = None) -> dict[str, object]:
    del price
    symbol = symbol.zfill(6)
    if quantity <= 0:
        raise ValueError("Quantity must be greater than 0")
    if quantity % 100 != 0:
        raise ValueError("Quantity must be a multiple of 100")

    latest_price = get_latest_price(symbol)
    trade_price = latest_price
    amount = trade_price * quantity
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with connect_db() as conn:
        account = conn.execute(f"select * from {PAPER_ACCOUNT_TABLE} where id = 1").fetchone()
        if account is None:
            raise ValueError("Paper account is not initialized")

        cash = float(account["cash"])
        position = conn.execute(
            f"select * from {PAPER_POSITION_TABLE} where symbol = ?",
            (symbol,),
        ).fetchone()

        if side == "buy":
            if cash < amount:
                raise ValueError("Insufficient cash")
            new_cash = cash - amount
            if position is None:
                conn.execute(
                    f"""
                    insert into {PAPER_POSITION_TABLE} (symbol, quantity, avg_cost, updated_at)
                    values (?, ?, ?, ?)
                    """,
                    (symbol, quantity, trade_price, now),
                )
            else:
                old_qty = int(position["quantity"])
                old_cost = float(position["avg_cost"])
                new_qty = old_qty + quantity
                new_cost = (old_qty * old_cost + amount) / new_qty
                conn.execute(
                    f"""
                    update {PAPER_POSITION_TABLE}
                    set quantity = ?, avg_cost = ?, updated_at = ?
                    where symbol = ?
                    """,
                    (new_qty, new_cost, now, symbol),
                )
        elif side == "sell":
            if position is None or int(position["quantity"]) < quantity:
                raise ValueError("Insufficient position")
            remaining = int(position["quantity"]) - quantity
            new_cash = cash + amount
            if remaining == 0:
                conn.execute(f"delete from {PAPER_POSITION_TABLE} where symbol = ?", (symbol,))
            else:
                conn.execute(
                    f"""
                    update {PAPER_POSITION_TABLE}
                    set quantity = ?, updated_at = ?
                    where symbol = ?
                    """,
                    (remaining, now, symbol),
                )
        else:
            raise ValueError("side must be buy or sell")

        conn.execute(
            f"update {PAPER_ACCOUNT_TABLE} set cash = ?, updated_at = ? where id = 1",
            (new_cash, now),
        )
        conn.execute(
            f"""
            insert into {PAPER_ORDER_TABLE}
                (symbol, side, quantity, price, amount, created_at)
            values (?, ?, ?, ?, ?, ?)
            """,
            (symbol, side, quantity, trade_price, amount, now),
        )
        conn.commit()

    return {
        "symbol": symbol,
        "side": side,
        "quantity": quantity,
        "price": trade_price,
        "amount": amount,
        "created_at": now,
    }


def _rebuild_account_from_orders() -> None:
    with connect_db() as conn:
        account = conn.execute(f"select * from {PAPER_ACCOUNT_TABLE} where id = 1").fetchone()
        if account is None:
            raise ValueError("Paper account is not initialized")

        initial_cash = float(account["initial_cash"])
        orders = conn.execute(f"select * from {PAPER_ORDER_TABLE} order by id asc").fetchall()
        cash = initial_cash
        positions: dict[str, dict[str, float]] = {}
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn.execute(f"delete from {PAPER_POSITION_TABLE}")

        for order in orders:
            symbol = str(order["symbol"])
            side = str(order["side"])
            quantity = int(order["quantity"])
            amount = float(order["amount"])

            if side == "buy":
                cash -= amount
                position = positions.get(symbol, {"quantity": 0, "avg_cost": 0.0})
                old_qty = int(position["quantity"])
                old_cost = float(position["avg_cost"])
                new_qty = old_qty + quantity
                new_cost = (old_qty * old_cost + amount) / new_qty
                positions[symbol] = {"quantity": new_qty, "avg_cost": new_cost}
            elif side == "sell":
                cash += amount
                position = positions.get(symbol)
                if position is None or int(position["quantity"]) < quantity:
                    raise ValueError(f"Cannot rebuild position from orders: {symbol}")
                remaining = int(position["quantity"]) - quantity
                if remaining == 0:
                    positions.pop(symbol, None)
                else:
                    positions[symbol] = {"quantity": remaining, "avg_cost": float(position["avg_cost"])}

        for symbol, position in positions.items():
            conn.execute(
                f"""
                insert into {PAPER_POSITION_TABLE} (symbol, quantity, avg_cost, updated_at)
                values (?, ?, ?, ?)
                """,
                (symbol, int(position["quantity"]), float(position["avg_cost"]), now),
            )

        if not orders:
            conn.execute("delete from sqlite_sequence where name = ?", (PAPER_ORDER_TABLE,))

        conn.execute(
            f"update {PAPER_ACCOUNT_TABLE} set cash = ?, updated_at = ? where id = 1",
            (cash, now),
        )
        conn.commit()
