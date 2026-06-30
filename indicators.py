from config import STRATEGIES


def add_moving_averages(rows: list[dict[str, object]]) -> None:
    closes = [float(row["close"]) for row in rows]
    for period in (5, 10, 20, 30, 60):
        key = f"ma{period}"
        for index, row in enumerate(rows):
            if index + 1 < period:
                row[key] = None
            else:
                row[key] = sum(closes[index + 1 - period : index + 1]) / period
    for period in (6, 12, 24):
        key = f"bias{period}"
        for index, row in enumerate(rows):
            if index + 1 < period:
                row[key] = None
                continue
            avg = sum(closes[index + 1 - period : index + 1]) / period
            row[key] = (float(row["close"]) - avg) / avg * 100 if avg else None


def technical_signals(rows: list[dict[str, object]]) -> dict[str, object]:
    if not rows:
        return {"summary": ["无数据"], "golden_crosses": [], "support": None, "resistance": None, "volume_ratio": None}

    latest = rows[-1]
    close = float(latest["close"])
    support, resistance = support_resistance(rows)
    golden_crosses = golden_crosses_ma5_ma10(rows)
    volume_ratio = latest_volume_ratio(rows)

    summary: list[str] = []
    if golden_crosses:
        last_cross = golden_crosses[-1]
        days_ago = len(rows) - 1 - int(last_cross["index"])
        summary.append(f"金叉: MA5上穿MA10，{days_ago}日前")
    else:
        summary.append("金叉: 近期未出现MA5/MA10金叉")

    if resistance is not None:
        distance = (resistance / close - 1) * 100 if close else 0
        summary.append(f"压力位: {fmt_price(resistance)}，距现价{distance:+.1f}%")
    if support is not None:
        distance = (close / support - 1) * 100 if support else 0
        summary.append(f"支撑位: {fmt_price(support)}，距现价{distance:+.1f}%")

    if volume_ratio is not None:
        if volume_ratio >= 2.0:
            state = "明显放量"
        elif volume_ratio >= 1.5:
            state = "放量"
        elif volume_ratio <= 0.7:
            state = "缩量"
        else:
            state = "量能正常"
        summary.append(f"量能: {state}，量比{volume_ratio:.2f}")

    return {
        "summary": summary,
        "golden_crosses": golden_crosses,
        "support": support,
        "resistance": resistance,
        "volume_ratio": volume_ratio,
    }


def golden_crosses_ma5_ma10(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    crosses: list[dict[str, object]] = []
    start = max(1, len(rows) - 120)
    for index in range(start, len(rows)):
        prev = rows[index - 1]
        current = rows[index]
        if None in (prev.get("ma5"), prev.get("ma10"), current.get("ma5"), current.get("ma10")):
            continue
        if float(prev["ma5"]) <= float(prev["ma10"]) and float(current["ma5"]) > float(current["ma10"]):
            crosses.append({"index": index, "date": current["date"], "price": float(current["close"])})
    return crosses


def support_resistance(rows: list[dict[str, object]]) -> tuple[float | None, float | None]:
    if not rows:
        return None, None

    latest_close = float(rows[-1]["close"])
    recent = rows[-60:] if len(rows) >= 60 else rows
    lows = sorted({float(row["low"]) for row in recent if float(row["low"]) <= latest_close})
    highs = sorted({float(row["high"]) for row in recent if float(row["high"]) >= latest_close})
    support = lows[-1] if lows else min(float(row["low"]) for row in recent)
    resistance = highs[0] if highs else max(float(row["high"]) for row in recent)
    return support, resistance


def latest_volume_ratio(rows: list[dict[str, object]]) -> float | None:
    if len(rows) < 21:
        return None
    latest_volume = float(rows[-1]["volume"])
    avg20 = sum(float(row["volume"]) for row in rows[-21:-1]) / 20
    return latest_volume / avg20 if avg20 else None


def volume_ratio_at(rows: list[dict[str, object]], index: int) -> float | None:
    if index < 20 or index >= len(rows):
        return None
    avg20 = sum(float(row["volume"]) for row in rows[index - 20 : index]) / 20
    return float(rows[index]["volume"]) / avg20 if avg20 else None


def score_strategy(rows: list[dict[str, object]], strategy: str) -> tuple[float, list[str]]:
    trend_score, trend_detail = score_trend(rows)
    momentum_score, momentum_detail = score_momentum(rows)
    volume_score, volume_detail = score_volume_price(rows)
    ma_score, ma_detail = score_ma_alignment(rows)

    if strategy == "趋势强度":
        return trend_score, trend_detail
    if strategy == "动量突破":
        return momentum_score, momentum_detail
    if strategy == "量价配合":
        return volume_score, volume_detail
    if strategy == "均线多头":
        return ma_score, ma_detail

    score = trend_score * 0.30 + momentum_score * 0.25 + volume_score * 0.20 + ma_score * 0.25
    details = [
        f"趋势{trend_score:.0f}",
        f"动量{momentum_score:.0f}",
        f"量价{volume_score:.0f}",
        f"均线{ma_score:.0f}",
    ]
    return clamp_score(score), details


def score_trend(rows: list[dict[str, object]]) -> tuple[float, list[str]]:
    if not rows:
        return 0.0, ["数据不足"]
    latest = rows[-1]
    close = float(latest["close"])
    ma20 = latest.get("ma20")
    ma60 = latest.get("ma60")
    score = 45.0
    details: list[str] = []

    if ma20 is not None:
        distance = (close / float(ma20) - 1) * 100
        score += clamp(distance * 2.2, -18, 22)
        details.append(f"收盘距MA20 {distance:+.1f}%")
    if ma20 is not None and ma60 is not None:
        spread = (float(ma20) / float(ma60) - 1) * 100
        score += clamp(spread * 2.0, -16, 22)
        details.append(f"MA20/MA60 {spread:+.1f}%")
    if len(rows) >= 21:
        ret20 = return_pct(rows, -21, -1)
        score += clamp(ret20 * 1.3, -18, 20)
        details.append(f"20日涨跌 {ret20:+.1f}%")

    return clamp_score(score), details or ["数据不足"]


def score_momentum(rows: list[dict[str, object]]) -> tuple[float, list[str]]:
    if not rows:
        return 0.0, ["数据不足"]
    close = float(rows[-1]["close"])
    score = 45.0
    details: list[str] = []

    if len(rows) >= 21:
        ret20 = return_pct(rows, -21, -1)
        score += clamp(ret20 * 1.8, -20, 28)
        details.append(f"20日动量 {ret20:+.1f}%")
        high20 = max(float(row["high"]) for row in rows[-20:])
        breakout = (close / high20 - 1) * 100
        score += 18 if close >= high20 * 0.995 else clamp(breakout * 2.0, -12, 8)
        details.append(f"距20日高点 {breakout:+.1f}%")
    if len(rows) >= 6:
        ret5 = return_pct(rows, -6, -1)
        score += clamp(ret5 * 2.0, -12, 18)
        details.append(f"5日涨跌 {ret5:+.1f}%")

    return clamp_score(score), details or ["数据不足"]


def score_volume_price(rows: list[dict[str, object]]) -> tuple[float, list[str]]:
    if not rows:
        return 0.0, ["数据不足"]
    latest = rows[-1]
    close = float(latest["close"])
    open_price = float(latest["open"])
    volume = float(latest["volume"])
    score = 45.0
    details: list[str] = []

    if len(rows) >= 21:
        avg20 = sum(float(row["volume"]) for row in rows[-21:-1]) / 20
        ratio = volume / avg20 if avg20 else 1
        score += clamp((ratio - 1) * 22, -15, 20)
        details.append(f"量比20日 {ratio:.2f}")
    day_change = (close / open_price - 1) * 100 if open_price else 0
    score += clamp(day_change * 4.0, -18, 18)
    details.append(f"日内涨跌 {day_change:+.1f}%")
    if len(rows) >= 2:
        prev_close = float(rows[-2]["close"])
        close_change = (close / prev_close - 1) * 100 if prev_close else 0
        score += clamp(close_change * 2.0, -12, 16)
        details.append(f"较昨收 {close_change:+.1f}%")

    return clamp_score(score), details


def score_ma_alignment(rows: list[dict[str, object]]) -> tuple[float, list[str]]:
    if not rows:
        return 0.0, ["数据不足"]
    latest = rows[-1]
    close = float(latest["close"])
    ma_values = [latest.get(key) for key in ("ma5", "ma10", "ma20", "ma30", "ma60")]
    if any(value is None for value in ma_values):
        return 35.0, ["MA数据不足"]

    ma5, ma10, ma20, ma30, ma60 = [float(value) for value in ma_values]
    score = 35.0
    details: list[str] = []
    alignment = [close, ma5, ma10, ma20, ma30, ma60]
    ordered_pairs = sum(1 for left, right in zip(alignment, alignment[1:]) if left >= right)
    score += ordered_pairs * 10
    details.append(f"多头排列 {ordered_pairs}/5")

    spread = (ma5 / ma60 - 1) * 100
    score += clamp(spread * 1.3, -12, 18)
    details.append(f"MA5/MA60 {spread:+.1f}%")

    if len(rows) >= 66:
        ma60_prev = rows[-6].get("ma60")
        if ma60_prev:
            slope = (ma60 / float(ma60_prev) - 1) * 100
            score += clamp(slope * 5.0, -12, 14)
            details.append(f"MA60斜率 {slope:+.1f}%")

    return clamp_score(score), details


def return_pct(rows: list[dict[str, object]], start_index: int, end_index: int) -> float:
    start = float(rows[start_index]["close"])
    end = float(rows[end_index]["close"])
    return (end / start - 1) * 100 if start else 0


def clamp_score(value: float) -> float:
    return clamp(value, 0, 100)


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def fmt_price(value: object) -> str:
    return f"{float(value):.2f}"
