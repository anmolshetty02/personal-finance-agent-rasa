from __future__ import annotations
from typing import Any, Dict, List, Text

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from actions.alpaca_client import (
    get_account_summary, get_positions, get_position, submit_order,
    get_open_orders, cancel_all_orders_for_symbol, cancel_all_orders,
)
from actions.market_data import get_current_price, get_day_change_pct

TICKER_ALIASES = {
    "apple": "AAPL", "microsoft": "MSFT", "nvidia": "NVDA", "tesla": "TSLA",
    "amazon": "AMZN", "google": "GOOGL", "alphabet": "GOOGL", "meta": "META",
    "toyota": "7203.T", "asml": "ASML.AS", "sap": "SAP.DE", "lvmh": "MC.PA",
    "alibaba": "9988.HK", "bitcoin": "BTC-USD", "btc": "BTCUSD",
    "ethereum": "ETH-USD", "eth": "ETHUSD", "solana": "SOL-USD", "sol": "SOLUSD",
}


def resolve_ticker(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    return TICKER_ALIASES.get(cleaned, raw.strip().upper())


class ActionPortfolioSummary(Action):
    def name(self) -> Text:
        return "action_portfolio_summary"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)
        try:
            acct = get_account_summary(username)
            positions = get_positions(username)
            pending = get_open_orders(username)
            total = acct["portfolio_value"]
            cash = acct["cash"]
            parts = [f"${cash:,.0f} cash", f"{len(positions)} filled position(s)"]
            if pending:
                syms = ", ".join(o["symbol"] for o in pending)
                parts.append(f"{len(pending)} pending order(s): {syms}")
            breakdown = " | ".join(parts)
            return [
                SlotSet("portfolio_total_usd", round(total, 2)),
                SlotSet("portfolio_breakdown", breakdown),
            ]
        except Exception as e:
            return [
                SlotSet("portfolio_total_usd", 0),
                SlotSet("portfolio_breakdown", f"Could not reach Alpaca: {e}"),
            ]


class ActionAccountDetail(Action):
    def name(self) -> Text:
        return "action_account_detail"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)
        try:
            positions = get_positions(username)
            if not positions:
                return [SlotSet("account_found", True), SlotSet("account_detail", "No open positions in your Alpaca paper account.")]
            lines = []
            for p in positions:
                pl = p["unrealized_pl"] or 0
                plpc = (p["unrealized_plpc"] or 0) * 100
                lines.append(
                    f"{p['symbol']}: {p['qty']} @ ${p['avg_entry_price']:.2f} "
                    f"→ ${p['market_value']:,.0f} (P&L ${pl:+,.0f}, {plpc:+.1f}%)"
                )
            detail = " | ".join(lines)
            return [SlotSet("account_found", True), SlotSet("account_detail", detail)]
        except Exception as e:
            return [SlotSet("account_found", False), SlotSet("account_detail", str(e))]


class ActionStockQuote(Action):
    def name(self) -> Text:
        return "action_stock_quote"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        symbol = resolve_ticker(tracker.get_slot("quote_symbol") or "")
        price = get_current_price(symbol)
        chg = get_day_change_pct(symbol)
        if price is None:
            return [SlotSet("quote_found", False), SlotSet("quote_result", f"Could not fetch price for {symbol}.")]
        chg_str = f" ({chg:+.2f}% today)" if chg is not None else ""
        result = f"{symbol} is trading at ${price:,.2f}{chg_str}"
        return [
            SlotSet("quote_found", True),
            SlotSet("quote_result", result),
            SlotSet("quote_price", price),
        ]


class ActionStockPnL(Action):
    def name(self) -> Text:
        return "action_stock_pnl"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)
        symbol = resolve_ticker(tracker.get_slot("pnl_symbol") or "")
        pos = get_position(symbol, username)
        if not pos:
            return [SlotSet("pnl_found", False), SlotSet("pnl_result", f"No {symbol} position found in your Alpaca account.")]
        pl = pos["unrealized_pl"] or 0
        plpc = (pos["unrealized_plpc"] or 0) * 100
        result = (
            f"{symbol}: {pos['qty']} units @ ${pos['avg_entry_price']:.2f} "
            f"= ${pos['market_value']:,.0f}. P&L: ${pl:+,.0f} ({plpc:+.1f}%)"
        )
        return [SlotSet("pnl_found", True), SlotSet("pnl_result", result)]


class ActionAddPosition(Action):
    def name(self) -> Text:
        return "action_add_position"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)
        symbol = resolve_ticker(tracker.get_slot("manage_symbol") or "")
        qty_raw = tracker.get_slot("manage_quantity")
        try:
            quantity = float(qty_raw)
        except (TypeError, ValueError):
            return [SlotSet("manage_success", False), SlotSet("manage_result", "I need a valid quantity to buy.")]
        try:
            order = submit_order(symbol, quantity, "buy", username)
            result = (
                f"Buy order submitted: {quantity} {symbol}. "
                f"Order ID: {order['id'][:8]}… Status: {order['status']}. "
                f"Check your Alpaca dashboard to confirm the fill."
            )
            from actions.memory_store import save_memory
            price = get_current_price(symbol) or 0
            save_memory(username, f"Bought {quantity} {symbol} at ~${price:,.2f}", "trade")
            return [SlotSet("manage_success", True), SlotSet("manage_result", result)]
        except Exception as e:
            return [SlotSet("manage_success", False), SlotSet("manage_result", f"Order failed: {e}")]


class ActionRemovePosition(Action):
    def name(self) -> Text:
        return "action_remove_position"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)
        symbol = resolve_ticker(tracker.get_slot("manage_symbol") or "")
        qty_raw = tracker.get_slot("manage_quantity")
        pos = get_position(symbol, username)
        if not pos:
            return [SlotSet("manage_success", False), SlotSet("manage_result", f"No {symbol} position found in your Alpaca account.")]
        try:
            qty = float(qty_raw) if qty_raw else pos["qty"]
            order = submit_order(symbol, qty, "sell", username)
            result = (
                f"Sell order submitted: {qty} {symbol}. "
                f"Order ID: {order['id'][:8]}… Status: {order['status']}. "
                f"Check your Alpaca dashboard to see the trade execute."
            )
            from actions.memory_store import save_memory
            price = get_current_price(symbol) or 0
            save_memory(username, f"Sold {qty} {symbol} at ~${price:,.2f}", "trade")
            return [SlotSet("manage_success", True), SlotSet("manage_result", result)]
        except Exception as e:
            return [SlotSet("manage_success", False), SlotSet("manage_result", f"Order failed: {e}")]


class ActionManagePositionRouter(Action):
    def name(self) -> Text:
        return "action_manage_position_router"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        action = (tracker.get_slot("manage_action") or "").lower().strip()
        if action == "add":
            return ActionAddPosition().run(dispatcher, tracker, domain)
        else:
            return ActionRemovePosition().run(dispatcher, tracker, domain)


class ActionCancelOrders(Action):
    def name(self) -> Text:
        return "action_cancel_orders"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)
        symbol = resolve_ticker(tracker.get_slot("manage_symbol") or "")
        try:
            if symbol:
                n = cancel_all_orders_for_symbol(symbol, username)
                if n:
                    result = f"Cancelled {n} pending order(s) for {symbol}."
                else:
                    result = f"No pending orders found for {symbol}."
            else:
                cancel_all_orders(username)
                result = "All pending orders have been cancelled."
            return [SlotSet("manage_success", True), SlotSet("manage_result", result)]
        except Exception as e:
            return [SlotSet("manage_success", False), SlotSet("manage_result", f"Cancel failed: {e}")]


class ActionAIAdvisor(Action):
    def name(self) -> Text:
        return "action_ai_advisor"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        import os
        import anthropic
        from actions.market_data import get_current_price, get_day_change_pct
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)

        try:
            from actions.memory_store import format_memories_for_prompt, extract_and_save_memories

            acct = get_account_summary(username)
            positions = get_positions(username)
            pending = get_open_orders(username)
            user_question = tracker.latest_message.get("text", "")

            # Build portfolio context
            portfolio_ctx = f"Portfolio value: ${acct['portfolio_value']:,.2f} | Cash: ${acct['cash']:,.2f}\n"
            if positions:
                portfolio_ctx += "Open positions:\n"
                for p in positions:
                    pl = p["unrealized_pl"] or 0
                    plpc = (p["unrealized_plpc"] or 0) * 100
                    portfolio_ctx += f"  {p['symbol']}: {p['qty']} shares @ ${p['avg_entry_price']:.2f}, current ${p['current_price']:.2f}, P&L ${pl:+,.0f} ({plpc:+.1f}%)\n"
            else:
                portfolio_ctx += "No filled positions yet.\n"
            if pending:
                portfolio_ctx += f"Pending orders: {', '.join(o['symbol'] + ' (' + o['side'] + ')' for o in pending)}\n"

            # Include cross-session memory
            memory_ctx = format_memories_for_prompt(username)

            client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
            response = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=400,
                messages=[{
                    "role": "user",
                    "content": (
                        f"You are a persistent financial advisor who remembers past conversations.\n"
                        f"{memory_ctx}\n\n"
                        f"Current Alpaca paper portfolio:\n{portfolio_ctx}\n"
                        f"User question: {user_question}\n\n"
                        "Give a direct, practical answer in 2-3 sentences. "
                        "Reference past context if relevant. "
                        "Be specific: name tickers and share counts. "
                        "End with one line of exact commands the user can say, like: "
                        "'To act on this, say: buy 52 shares of SPY, or buy 26 shares of QQQ.' "
                        "This is paper trading — not real financial advice."
                    )
                }]
            )
            advice = response.content[0].text

            # Async memory extraction (non-blocking — saves facts for future sessions)
            import threading
            threading.Thread(
                target=extract_and_save_memories,
                args=(username, user_question, advice),
                daemon=True,
            ).start()

        except Exception as e:
            advice = f"I couldn't fetch your portfolio data right now: {e}"

        return [SlotSet("advisor_response", advice)]


class ActionSellAdvisor(Action):
    def name(self) -> Text:
        return "action_sell_advisor"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        import os
        import anthropic
        from actions.portfolio import get_user_from_sender
        username = get_user_from_sender(tracker.sender_id)

        cash_needed = tracker.get_slot("cash_needed") or 0
        try:
            acct = get_account_summary(username)
            positions = get_positions(username)

            if not positions:
                return [SlotSet("sell_recommendation", "You have no open positions to sell. Your account has ${:,.0f} in cash.".format(acct['cash']))]

            pos_lines = "\n".join(
                "  {}: {} shares, avg cost ${:.2f}, current ${:.2f}, P&L ${:+,.0f} ({:+.1f}%)".format(
                    p["symbol"], p["qty"], p["avg_entry_price"],
                    p["current_price"] or 0,
                    p["unrealized_pl"] or 0,
                    (p["unrealized_plpc"] or 0) * 100
                ) for p in positions
            )

            client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
            response = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=500,
                messages=[{
                    "role": "user",
                    "content": (
                        f"You are a concise financial advisor for a paper trading account.\n"
                        f"Portfolio value: ${acct['portfolio_value']:,.2f} | Cash: ${acct['cash']:,.2f}\n"
                        f"Open positions:\n{pos_lines}\n\n"
                        f"The user needs ${cash_needed:,.0f} in cash. "
                        f"Recommend which position(s) to sell, in order of priority. "
                        f"Prefer selling losers first, keep winners. "
                        f"Be specific: name the ticker, quantity to sell, and expected proceeds. "
                        f"Keep it under 4 sentences. Note this is paper trading."
                    )
                }]
            )
            recommendation = response.content[0].text
        except Exception as e:
            recommendation = f"Could not analyze portfolio: {e}"

        return [SlotSet("sell_recommendation", recommendation)]


class ActionPreviewOrder(Action):
    def name(self) -> Text:
        return "action_preview_order"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        symbol = resolve_ticker(tracker.get_slot("manage_symbol") or "")
        qty_raw = tracker.get_slot("manage_quantity")
        action = (tracker.get_slot("manage_action") or "buy").lower()

        try:
            qty = float(qty_raw) if qty_raw else 0
        except (TypeError, ValueError):
            qty = 0

        price = get_current_price(symbol)
        if price and qty:
            total = price * qty
            preview = f"{'Buy' if action == 'add' else 'Sell'} {qty} {symbol} at ~${price:,.2f} = ~${total:,.0f}. Say yes to confirm or no to cancel."
        else:
            preview = f"{'Buy' if action == 'add' else 'Sell'} {qty} {symbol}. Say yes to confirm or no to cancel."

        return [SlotSet("manage_preview", preview)]
