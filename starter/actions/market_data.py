from __future__ import annotations
from typing import Dict, List, Optional
import yfinance as yf


def get_current_price(symbol: str) -> Optional[float]:
    try:
        info = yf.Ticker(symbol).fast_info
        price = getattr(info, "last_price", None) or getattr(info, "previous_close", None)
        return round(float(price), 4) if price and price == price else None
    except Exception:
        return None


def get_prices_bulk(symbols: List[str]) -> Dict[str, Optional[float]]:
    result: Dict[str, Optional[float]] = {s: None for s in symbols}
    if not symbols:
        return result
    # Try bulk first, fall back to individual fetches for any that return None
    try:
        raw = yf.download(symbols, period="1d", auto_adjust=True, progress=False)
        close = raw["Close"] if "Close" in raw.columns else raw
        last_row = close.iloc[-1]
        for sym in symbols:
            try:
                val = last_row[sym] if sym in last_row else None
                result[sym] = round(float(val), 4) if val and val == val else None
            except Exception:
                pass
    except Exception:
        pass
    # Fall back to individual fast_info for anything still None
    missing = [s for s in symbols if result[s] is None]
    for sym in missing:
        result[sym] = get_current_price(sym)
    return result


def get_day_change_pct(symbol: str) -> Optional[float]:
    try:
        info = yf.Ticker(symbol).fast_info
        prev = getattr(info, "previous_close", None)
        curr = getattr(info, "last_price", None)
        if prev and curr and float(prev) != 0:
            return round((float(curr) - float(prev)) / float(prev) * 100, 2)
    except Exception:
        pass
    return None


def get_movers(symbols: List[str], top_n: int = 5) -> List[Dict]:
    movers = []
    for sym in symbols:
        chg = get_day_change_pct(sym)
        if chg is not None:
            movers.append({"symbol": sym, "change_pct": chg})
    movers.sort(key=lambda x: abs(x["change_pct"]), reverse=True)
    return movers[:top_n]
