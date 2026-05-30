"""Alpaca paper trading client — per-user credentials with env-var fallback."""
from __future__ import annotations
import os
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

load_dotenv()


def _client(username: str = ""):
    from alpaca.trading.client import TradingClient
    api_key = None
    api_secret = None
    if username:
        try:
            from actions.portfolio import load_user_alpaca_creds
            creds = load_user_alpaca_creds(username)
            if creds:
                api_key = creds["api_key"]
                api_secret = creds["api_secret"]
        except Exception:
            pass
    if not api_key:
        api_key = os.environ.get("ALPACA_API_KEY", "")
        api_secret = os.environ.get("ALPACA_API_SECRET", "")
    if not api_key or not api_secret:
        raise RuntimeError("No Alpaca credentials available for this user.")
    return TradingClient(api_key=api_key, secret_key=api_secret, paper=True)


def _mock_positions(username: str) -> List[Dict[str, Any]]:
    """Build positions from users.json mock holdings, enriched with live yfinance prices."""
    try:
        from actions.portfolio import load_accounts
        from actions.market_data import get_prices_bulk
        accounts = load_accounts(username).get("accounts", {})
        if not accounts:
            return []
        # Aggregate across all sub-accounts
        holdings: Dict[str, Dict] = {}
        for acct in accounts.values():
            for sym, info in acct.get("holdings", {}).items():
                if sym not in holdings:
                    holdings[sym] = {"qty": 0.0, "avg_cost": float(info.get("avg_cost", 0))}
                holdings[sym]["qty"] += float(info.get("quantity", 0))
        if not holdings:
            return []
        prices = get_prices_bulk(list(holdings.keys()))
        result = []
        for sym, h in holdings.items():
            qty, cost = h["qty"], h["avg_cost"]
            price = prices.get(sym) or cost
            market_val = qty * price
            pl = (price - cost) * qty
            plpc = (price - cost) / cost if cost else 0.0
            result.append({
                "symbol": sym, "qty": qty,
                "avg_entry_price": cost, "current_price": price,
                "market_value": market_val,
                "unrealized_pl": pl, "unrealized_plpc": plpc,
            })
        return result
    except Exception:
        return []


def get_account_summary(username: str = "") -> Dict[str, Any]:
    acct = _client(username).get_account()
    cash = float(acct.cash)
    portfolio_value = float(acct.portfolio_value)
    buying_power = float(acct.buying_power)
    # If Alpaca account has no real positions, augment with mock portfolio value
    if float(acct.equity) <= cash + 1:
        mock = _mock_positions(username)
        if mock:
            invested = sum(p["market_value"] for p in mock)
            portfolio_value = cash + invested
    return {
        "portfolio_value": portfolio_value,
        "cash": cash,
        "buying_power": buying_power,
        "equity": float(acct.equity),
    }


def get_positions(username: str = "") -> List[Dict[str, Any]]:
    positions = _client(username).get_all_positions()
    result = []
    for p in positions:
        result.append({
            "symbol": p.symbol,
            "qty": float(p.qty),
            "avg_entry_price": float(p.avg_entry_price),
            "current_price": float(p.current_price) if p.current_price else None,
            "market_value": float(p.market_value) if p.market_value else None,
            "unrealized_pl": float(p.unrealized_pl) if p.unrealized_pl else None,
            "unrealized_plpc": float(p.unrealized_plpc) if p.unrealized_plpc else None,
        })
    # Fall back to mock portfolio if Alpaca has nothing
    if not result:
        result = _mock_positions(username)
    return result


def get_position(symbol: str, username: str = "") -> Optional[Dict[str, Any]]:
    try:
        p = _client(username).get_open_position(symbol.upper())
        return {
            "symbol": p.symbol,
            "qty": float(p.qty),
            "avg_entry_price": float(p.avg_entry_price),
            "current_price": float(p.current_price) if p.current_price else None,
            "market_value": float(p.market_value) if p.market_value else None,
            "unrealized_pl": float(p.unrealized_pl) if p.unrealized_pl else None,
            "unrealized_plpc": float(p.unrealized_plpc) if p.unrealized_plpc else None,
        }
    except Exception:
        pass
    # Fall back to mock data
    for p in _mock_positions(username):
        if p["symbol"] == symbol.upper():
            return p
    return None


def get_open_orders(username: str = "") -> List[Dict[str, Any]]:
    from alpaca.trading.requests import GetOrdersRequest
    from alpaca.trading.enums import QueryOrderStatus
    orders = _client(username).get_orders(filter=GetOrdersRequest(status=QueryOrderStatus.OPEN))
    return [{
        "id": str(o.id),
        "symbol": o.symbol,
        "qty": float(o.qty),
        "side": str(o.side).split(".")[-1].lower(),
        "status": str(o.status).split(".")[-1].lower(),
    } for o in orders]


def cancel_all_orders_for_symbol(symbol: str, username: str = "") -> int:
    orders = get_open_orders(username)
    client = _client(username)
    cancelled = 0
    for o in orders:
        if o["symbol"] == symbol.upper():
            try:
                client.cancel_order_by_id(o["id"])
                cancelled += 1
            except Exception:
                pass
    return cancelled


def cancel_all_orders(username: str = "") -> int:
    _client(username).cancel_orders()
    return 1


def submit_order(symbol: str, qty: float, side: str, username: str = "") -> Dict[str, Any]:
    from alpaca.trading.enums import OrderSide, TimeInForce
    from alpaca.trading.requests import MarketOrderRequest

    order = _client(username).submit_order(
        MarketOrderRequest(
            symbol=symbol.upper(),
            qty=qty,
            side=OrderSide.BUY if side == "buy" else OrderSide.SELL,
            time_in_force=TimeInForce.DAY,
        )
    )
    return {
        "id": str(order.id),
        "symbol": order.symbol,
        "qty": float(order.qty),
        "side": str(order.side),
        "status": str(order.status),
    }
