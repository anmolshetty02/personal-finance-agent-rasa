# Finance Coworker — Exact Build Steps

Voice+text AI coworker that manages a multi-account global stock portfolio.
Fake holdings, real live prices via yfinance. Built on top of the Rasa CALM starter.

---

## Before You Start — Checklist

- [ ] `uv` installed → `which uv`
- [ ] Python 3.10 or 3.11 → `python3.10 --version`
- [ ] `.env` file exists in `starter/` with these keys:
  ```
  RASA_PRO_LICENSE=...
  NEBIUS_API_KEY=...
  SPEECHMATICS_API_KEY=
  RIME_API_KEY=
  ```
  Get Rasa license: https://rasa.com/rasa-pro-developer-edition-license-key-request
  Get Nebius key: https://tokenfactory.nebius.com

All commands below run from the `starter/` directory unless stated otherwise.

---

## Step 1 — Add dependencies (2 min)

Open `pyproject.toml` and add the `finance` group after the `mcp` line:

```toml
mcp = ["fastmcp>=2.11.0"]
finance = ["yfinance>=0.2.40", "pandas>=2.0.0"]   # ADD THIS LINE
```

Open `Makefile` and add these targets after the `install-agentic` block:

```makefile
.PHONY: install-finance
install-finance: check-uv ## Install yfinance + pandas for live market data
	$(UV) pip install -e ".[voice,mcp,finance]"
	@echo "$(GREEN)✓ Finance deps installed.$(RESET)"

.PHONY: run-finance-mcp
run-finance-mcp: ## Tab 0: Finance MCP tool server on :8001
	@echo "$(BLUE)Finance MCP tool server on :8001...$(RESET)"
	$(PYTHON) agentic/servers/finance_mcp_server/server.py

.PHONY: train-finance
train-finance: ## Train with all flows + finance sub-agent
	@echo "$(BLUE)Training (Finance)...$(RESET)"
	$(RASA) train --data data agentic/flows --sub-agents agentic/sub_agents

.PHONY: run-rasa-finance
run-rasa-finance: ## Rasa server with finance sub-agent
	@echo "$(MAGENTA)Rasa on :5005 with finance sub-agent...$(RESET)"
	$(RASA) run --enable-api --cors "*" --sub-agents agentic/sub_agents
```

Then run:
```bash
make install        # if first time — installs everything including Rasa
make install-finance  # adds yfinance + pandas
```

Smoke-test yfinance works:
```bash
.venv/bin/python -c "import yfinance as yf; print(yf.Ticker('AAPL').fast_info['last_price'])"
```
You should see a number like `213.45`. If you get `nan`, market is closed — that's fine.

---

## Step 2 — Seed the fake portfolio (2 min)

Create `.data/accounts.json`:

```json
{
  "accounts": {
    "US_EQUITY": {
      "name": "TD Ameritrade",
      "currency": "USD",
      "holdings": {
        "AAPL":  {"quantity": 50,  "avg_cost": 170.00},
        "MSFT":  {"quantity": 30,  "avg_cost": 380.00},
        "NVDA":  {"quantity": 20,  "avg_cost": 450.00},
        "TSLA":  {"quantity": 15,  "avg_cost": 200.00}
      }
    },
    "EU_EQUITY": {
      "name": "Interactive Brokers EU",
      "currency": "EUR",
      "holdings": {
        "SAP.DE":  {"quantity": 40, "avg_cost": 180.00},
        "ASML.AS": {"quantity": 10, "avg_cost": 680.00},
        "MC.PA":   {"quantity": 8,  "avg_cost": 700.00}
      }
    },
    "ASIA": {
      "name": "HSBC Asia",
      "currency": "USD",
      "holdings": {
        "7203.T":  {"quantity": 100, "avg_cost": 15.00},
        "9988.HK": {"quantity": 200, "avg_cost": 8.00}
      }
    },
    "CRYPTO": {
      "name": "Coinbase",
      "currency": "USD",
      "holdings": {
        "BTC-USD": {"quantity": 0.8,  "avg_cost": 45000.00},
        "ETH-USD": {"quantity": 10,   "avg_cost": 2500.00},
        "SOL-USD": {"quantity": 200,  "avg_cost": 100.00}
      }
    }
  }
}
```

---

## Step 3 — Portfolio store helper (5 min)

Create `actions/portfolio.py`:

```python
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, Optional

STORE = Path(".data/accounts.json")


def load_accounts() -> Dict[str, Any]:
    if not STORE.exists():
        return {"accounts": {}}
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"accounts": {}}


def save_accounts(data: Dict[str, Any]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def get_accounts(data: Dict[str, Any]) -> Dict[str, Any]:
    return data.get("accounts", {})


def find_account_for_symbol(data: Dict[str, Any], symbol: str) -> Optional[str]:
    for acct_id, acct in get_accounts(data).items():
        if symbol.upper() in acct.get("holdings", {}):
            return acct_id
    return None
```

---

## Step 4 — Market data helper (5 min)

Create `actions/market_data.py`:

```python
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
```

Smoke-test both helpers:
```bash
.venv/bin/python -c "
from actions.portfolio import load_accounts, get_accounts
from actions.market_data import get_current_price, get_prices_bulk
data = load_accounts()
accts = get_accounts(data)
print('Accounts:', list(accts.keys()))
prices = get_prices_bulk(['AAPL', 'MSFT', 'BTC-USD'])
print('Prices:', prices)
"
```

---

## Step 5 — Custom actions (25 min)

Create `actions/finance_actions.py`:

```python
from __future__ import annotations
from typing import Any, Dict, List, Text

from rasa_sdk import Action, Tracker
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher

from actions.portfolio import (
    load_accounts, save_accounts, get_accounts, find_account_for_symbol,
)
from actions.market_data import (
    get_current_price, get_prices_bulk, get_day_change_pct,
)

ACCOUNT_ALIASES = {
    "us": "US_EQUITY", "us equity": "US_EQUITY", "ameritrade": "US_EQUITY", "td": "US_EQUITY",
    "eu": "EU_EQUITY", "europe": "EU_EQUITY", "european": "EU_EQUITY", "ib": "EU_EQUITY",
    "asia": "ASIA", "asian": "ASIA", "hsbc": "ASIA",
    "crypto": "CRYPTO", "coinbase": "CRYPTO", "bitcoin account": "CRYPTO",
}

TICKER_ALIASES = {
    "apple": "AAPL", "microsoft": "MSFT", "nvidia": "NVDA", "tesla": "TSLA",
    "amazon": "AMZN", "google": "GOOGL", "alphabet": "GOOGL", "meta": "META",
    "toyota": "7203.T", "asml": "ASML.AS", "sap": "SAP.DE", "lvmh": "MC.PA",
    "alibaba": "9988.HK", "bitcoin": "BTC-USD", "btc": "BTC-USD",
    "ethereum": "ETH-USD", "eth": "ETH-USD", "solana": "SOL-USD", "sol": "SOL-USD",
}


def resolve_ticker(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    return TICKER_ALIASES.get(cleaned, raw.strip().upper())


def resolve_account(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    return ACCOUNT_ALIASES.get(cleaned, raw.strip().upper())


class ActionPortfolioSummary(Action):
    def name(self) -> Text:
        return "action_portfolio_summary"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        data = load_accounts()
        accounts = get_accounts(data)

        all_symbols = [sym for a in accounts.values() for sym in a["holdings"]]
        prices = get_prices_bulk(all_symbols)

        fx_rate = get_current_price("EURUSD=X") or 1.08

        total_usd = 0.0
        lines = []
        for acct_id, acct in accounts.items():
            acct_val = sum(
                (prices.get(sym) or 0) * pos["quantity"]
                for sym, pos in acct["holdings"].items()
            )
            if acct["currency"] == "EUR":
                acct_val *= fx_rate
            total_usd += acct_val
            lines.append(f"{acct['name']}: ${acct_val:,.0f}")

        breakdown = " | ".join(lines)
        return [
            SlotSet("portfolio_total_usd", round(total_usd, 2)),
            SlotSet("portfolio_breakdown", breakdown),
        ]


class ActionAccountDetail(Action):
    def name(self) -> Text:
        return "action_account_detail"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        raw = tracker.get_slot("account_name") or ""
        acct_id = resolve_account(raw)

        data = load_accounts()
        accounts = get_accounts(data)

        if acct_id not in accounts:
            return [SlotSet("account_found", False), SlotSet("account_detail", "")]

        acct = accounts[acct_id]
        symbols = list(acct["holdings"].keys())
        prices = get_prices_bulk(symbols)

        total_val = 0.0
        total_cost = 0.0
        lines = []
        for sym, pos in acct["holdings"].items():
            price = prices.get(sym)
            if price:
                val = price * pos["quantity"]
                cost = pos["avg_cost"] * pos["quantity"]
                pnl = val - cost
                pnl_pct = (pnl / cost * 100) if cost else 0
                lines.append(f"{sym}: {pos['quantity']} @ ${price:.2f} → ${val:,.0f} (P&L {pnl:+,.0f}, {pnl_pct:+.1f}%)")
                total_val += val
                total_cost += cost

        total_pnl = total_val - total_cost
        detail = (
            f"{acct['name']} total: ${total_val:,.0f} | P&L: ${total_pnl:+,.0f} | "
            + " | ".join(lines)
        )
        return [
            SlotSet("account_found", True),
            SlotSet("account_detail", detail),
        ]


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
        result = f"{symbol} is trading at ${price:,.4f}{chg_str}"
        return [
            SlotSet("quote_found", True),
            SlotSet("quote_result", result),
            SlotSet("quote_price", price),
        ]


class ActionStockPnL(Action):
    def name(self) -> Text:
        return "action_stock_pnl"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        symbol = resolve_ticker(tracker.get_slot("pnl_symbol") or "")
        price = get_current_price(symbol)

        if price is None:
            return [SlotSet("pnl_found", False), SlotSet("pnl_result", f"Could not fetch price for {symbol}.")]

        data = load_accounts()
        total_qty = 0.0
        total_cost = 0.0
        for acct in get_accounts(data).values():
            pos = acct["holdings"].get(symbol)
            if pos:
                total_qty += pos["quantity"]
                total_cost += pos["avg_cost"] * pos["quantity"]

        if total_qty == 0:
            return [SlotSet("pnl_found", False), SlotSet("pnl_result", f"No {symbol} position found in any account.")]

        total_val = price * total_qty
        pnl = total_val - total_cost
        pnl_pct = (pnl / total_cost * 100) if total_cost else 0
        result = (
            f"{symbol}: {total_qty} units @ ${price:,.4f} = ${total_val:,.0f}. "
            f"Cost basis ${total_cost:,.0f}. P&L: ${pnl:+,.0f} ({pnl_pct:+.1f}%)"
        )
        return [SlotSet("pnl_found", True), SlotSet("pnl_result", result)]


class ActionAddPosition(Action):
    def name(self) -> Text:
        return "action_add_position"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        symbol = resolve_ticker(tracker.get_slot("manage_symbol") or "")
        qty_raw = tracker.get_slot("manage_quantity")
        acct_raw = tracker.get_slot("manage_account") or "us"

        try:
            quantity = float(qty_raw)
        except (TypeError, ValueError):
            return [SlotSet("manage_success", False), SlotSet("manage_result", "I need a valid quantity to add.")]

        acct_id = resolve_account(acct_raw)
        price = get_current_price(symbol)
        if not price:
            return [SlotSet("manage_success", False), SlotSet("manage_result", f"Could not fetch price for {symbol}.")]

        data = load_accounts()
        accounts = get_accounts(data)
        if acct_id not in accounts:
            return [SlotSet("manage_success", False), SlotSet("manage_result", f"Account '{acct_raw}' not found. Try: US, EU, Asia, or Crypto.")]

        holdings = accounts[acct_id]["holdings"]
        if symbol in holdings:
            old_qty = holdings[symbol]["quantity"]
            old_cost = holdings[symbol]["avg_cost"]
            new_qty = old_qty + quantity
            new_avg = (old_qty * old_cost + quantity * price) / new_qty
            holdings[symbol] = {"quantity": round(new_qty, 6), "avg_cost": round(new_avg, 4)}
        else:
            holdings[symbol] = {"quantity": quantity, "avg_cost": price}

        save_accounts(data)
        result = (
            f"Added {quantity} {symbol} to {accounts[acct_id]['name']} at ${price:.2f}. "
            f"New position: {holdings[symbol]['quantity']} units."
        )
        return [SlotSet("manage_success", True), SlotSet("manage_result", result)]


class ActionRemovePosition(Action):
    def name(self) -> Text:
        return "action_remove_position"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        symbol = resolve_ticker(tracker.get_slot("manage_symbol") or "")
        qty_raw = tracker.get_slot("manage_quantity")

        try:
            quantity: float | None = float(qty_raw) if qty_raw else None
        except (TypeError, ValueError):
            quantity = None

        data = load_accounts()
        acct_id = find_account_for_symbol(data, symbol)
        if not acct_id:
            return [SlotSet("manage_success", False), SlotSet("manage_result", f"No {symbol} position found in any account.")]

        holdings = get_accounts(data)[acct_id]["holdings"]
        old_qty = holdings[symbol]["quantity"]

        if quantity is None or quantity >= old_qty:
            del holdings[symbol]
            msg = f"Removed entire {symbol} position ({old_qty} units) from account."
        else:
            holdings[symbol]["quantity"] = round(old_qty - quantity, 6)
            msg = f"Reduced {symbol} by {quantity}. Remaining: {holdings[symbol]['quantity']} units."

        save_accounts(data)
        return [SlotSet("manage_success", True), SlotSet("manage_result", msg)]


class ActionManagePositionRouter(Action):
    def name(self) -> Text:
        return "action_manage_position_router"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        action = (tracker.get_slot("manage_action") or "").lower().strip()
        if action == "add":
            return ActionAddPosition().run(dispatcher, tracker, domain)
        else:
            return ActionRemovePosition().run(dispatcher, tracker, domain)
```

Update `actions/__init__.py` — add at the bottom:

```python
from actions.finance_actions import (  # noqa: F401
    ActionPortfolioSummary,
    ActionAccountDetail,
    ActionStockQuote,
    ActionStockPnL,
    ActionAddPosition,
    ActionRemovePosition,
    ActionManagePositionRouter,
)
```

---

## Step 6 — Domain (10 min)

Create `domain/finance.yml`:

```yaml
version: "3.1"

actions:
  - action_portfolio_summary
  - action_account_detail
  - action_stock_quote
  - action_stock_pnl
  - action_manage_position_router

slots:
  portfolio_total_usd:
    type: float
    mappings:
      - type: controlled
  portfolio_breakdown:
    type: text
    mappings:
      - type: controlled

  account_name:
    type: text
    mappings:
      - type: from_llm
  account_found:
    type: bool
    mappings:
      - type: controlled
  account_detail:
    type: text
    mappings:
      - type: controlled

  quote_symbol:
    type: text
    mappings:
      - type: from_llm
  quote_found:
    type: bool
    mappings:
      - type: controlled
  quote_result:
    type: text
    mappings:
      - type: controlled
  quote_price:
    type: float
    mappings:
      - type: controlled

  pnl_symbol:
    type: text
    mappings:
      - type: from_llm
  pnl_found:
    type: bool
    mappings:
      - type: controlled
  pnl_result:
    type: text
    mappings:
      - type: controlled

  manage_symbol:
    type: text
    mappings:
      - type: from_llm
  manage_quantity:
    type: float
    mappings:
      - type: from_llm
  manage_account:
    type: text
    mappings:
      - type: from_llm
  manage_action:
    type: categorical
    values:
      - add
      - remove
    mappings:
      - type: from_llm
  manage_success:
    type: bool
    mappings:
      - type: controlled
  manage_result:
    type: text
    mappings:
      - type: controlled

responses:
  utter_portfolio_summary:
    - text: "Your portfolio is worth ${portfolio_total_usd} across all accounts. {portfolio_breakdown}"

  utter_ask_account_name:
    - text: "Which account? I track US (TD Ameritrade), EU (IB EU), Asia (HSBC), and Crypto (Coinbase)."
  utter_account_detail:
    - text: "{account_detail}"
  utter_account_not_found:
    - text: "I didn't recognise that account. Try: US, EU, Asia, or Crypto."

  utter_ask_quote_symbol:
    - text: "Which stock or asset? Give me a ticker like AAPL, BTC-USD, or just say Apple."
  utter_quote_result:
    - text: "{quote_result}"
  utter_quote_not_found:
    - text: "{quote_result}"

  utter_ask_pnl_symbol:
    - text: "Which position should I pull up P&L for?"
  utter_pnl_result:
    - text: "{pnl_result}"
  utter_pnl_not_found:
    - text: "{pnl_result}"

  utter_ask_manage_symbol:
    - text: "Which ticker? (e.g. NVDA, Toyota, BTC)"
  utter_ask_manage_action:
    - text: "Are you adding or removing shares?"
  utter_ask_manage_quantity:
    - text: "How many shares or units?"
  utter_ask_manage_account:
    - text: "Which account — US, EU, Asia, or Crypto?"
  utter_manage_success:
    - text: "{manage_result}"
  utter_manage_failure:
    - text: "{manage_result}"
```

---

## Step 7 — Flows (15 min)

Create `data/flows/portfolio_summary.yml`:

```yaml
flows:
  portfolio_summary:
    description: >
      Show the total value of the user's global stock portfolio across all accounts.
      Triggers for: "what's my portfolio worth", "total portfolio value", "how much
      do I have", "show me my portfolio", "portfolio overview".
    steps:
      - action: action_portfolio_summary
      - action: utter_portfolio_summary
      - action: utter_can_do_something_else
```

Create `data/flows/account_detail.yml`:

```yaml
flows:
  account_detail:
    description: >
      Show the value, holdings, and P&L for a single brokerage account.
      Triggers for: "how is my EU account doing", "show my US portfolio",
      "what's in my crypto account", "Asia account performance", "IB EU holdings".
    steps:
      - collect: account_name
        description: "Which account to look up: US, EU, Asia, or Crypto."
      - action: action_account_detail
        next:
          - if: slots.account_found
            then:
              - action: utter_account_detail
                next: wrap_up
          - else:
              - action: utter_account_not_found
                next: wrap_up
      - id: wrap_up
        action: utter_can_do_something_else
```

Create `data/flows/stock_quote.yml`:

```yaml
flows:
  stock_quote:
    description: >
      Look up the current live price of any stock, ETF, or crypto asset.
      Triggers for: "what's Apple trading at", "TSLA price", "how much is
      Bitcoin", "get me a quote for ASML", "what's NVDA at right now".
    steps:
      - collect: quote_symbol
        description: "The ticker or company name to price, e.g. AAPL, Toyota, BTC-USD."
      - action: action_stock_quote
        next:
          - if: slots.quote_found
            then:
              - action: utter_quote_result
                next: wrap_up
          - else:
              - action: utter_quote_not_found
                next: wrap_up
      - id: wrap_up
        action: utter_can_do_something_else
```

Create `data/flows/stock_pnl.yml`:

```yaml
flows:
  stock_pnl:
    description: >
      Calculate the current profit or loss on a specific stock position.
      Triggers for: "what's my P&L on Tesla", "how much am I up on Apple",
      "am I making money on NVDA", "my Bitcoin profit", "TSLA gains".
    steps:
      - collect: pnl_symbol
        description: "Ticker or company name to check P&L for, e.g. TSLA, Apple, Bitcoin."
      - action: action_stock_pnl
        next:
          - if: slots.pnl_found
            then:
              - action: utter_pnl_result
                next: wrap_up
          - else:
              - action: utter_pnl_not_found
                next: wrap_up
      - id: wrap_up
        action: utter_can_do_something_else
```

Create `data/flows/manage_position.yml`:

```yaml
flows:
  manage_position:
    description: >
      Add or remove a stock position in a brokerage account. Triggers for:
      "add 10 shares of NVDA to my US account", "buy 5 AAPL", "remove my
      Toyota position", "sell all Tesla", "delete my BTC position".
    steps:
      - collect: manage_symbol
        description: "The ticker or company name to add or remove, e.g. NVDA, Toyota, Bitcoin."
      - collect: manage_action
        description: "Whether to add or remove the position."
      - collect: manage_quantity
        description: "How many shares or units. Skip or say 'all' for a full removal."
      - collect: manage_account
        description: "Which account: US, EU, Asia, or Crypto. Default to US if unclear."
      - action: action_manage_position_router
        next:
          - if: slots.manage_success
            then:
              - action: utter_manage_success
                next: wrap_up
          - else:
              - action: utter_manage_failure
                next: wrap_up
      - id: wrap_up
        action: utter_can_do_something_else
```

---

## Step 8 — Train and test Level 1 (15 min)

Open **3 terminals**, all in `starter/`:

**Terminal 1:**
```bash
make run-actions
```

**Terminal 2:**
```bash
make train
make run-rasa
```
(wait for train to finish before running rasa)

**Terminal 3:**
```bash
make demo-text
```

Test these phrases one by one:
```
What's my total portfolio worth?
How is my EU account doing?
What's Tesla trading at?
What's my P&L on Apple?
Add 5 shares of NVDA to my US account
Remove my Toyota position
```

Everything working? Move to Step 9.

---

## Step 9 — Finance MCP server (15 min)

Create the directory:
```bash
mkdir -p agentic/servers/finance_mcp_server
```

Create `agentic/servers/finance_mcp_server/__init__.py` (empty file).

Create `agentic/servers/finance_mcp_server/server.py`:

```python
"""Finance MCP server — live market data + portfolio CRUD.
Run: make run-finance-mcp  ->  http://localhost:8001/mcp
"""
from __future__ import annotations
import json
import sys
from pathlib import Path
from typing import Optional

# Make actions/ importable when run from starter/ root
sys.path.insert(0, str(Path(__file__).parents[3]))

from fastmcp import FastMCP
from actions.portfolio import load_accounts, save_accounts, get_accounts, find_account_for_symbol
from actions.market_data import get_current_price, get_prices_bulk, get_day_change_pct, get_movers as _get_movers

mcp = FastMCP("Finance Tools")


@mcp.tool()
def get_price(symbol: str) -> str:
    """Get current live price for a single ticker (e.g. AAPL, BTC-USD, 7203.T).
    Returns JSON: {symbol, price, change_pct}"""
    price = get_current_price(symbol)
    chg = get_day_change_pct(symbol)
    return json.dumps({"symbol": symbol, "price": price, "change_pct": chg})


@mcp.tool()
def get_prices_bulk_tool(symbols_csv: str) -> str:
    """Get prices for multiple tickers. Pass comma-separated: 'AAPL,MSFT,TSLA'.
    Returns JSON dict of symbol -> price."""
    symbols = [s.strip() for s in symbols_csv.split(",") if s.strip()]
    return json.dumps(get_prices_bulk(symbols))


@mcp.tool()
def get_day_change(symbol: str) -> str:
    """Get today's % price change vs previous close.
    Returns JSON: {symbol, change_pct}"""
    chg = get_day_change_pct(symbol)
    return json.dumps({"symbol": symbol, "change_pct": chg})


@mcp.tool()
def get_movers(account_id: Optional[str] = None, top_n: int = 5) -> str:
    """Get biggest % movers today. account_id filters to one account's holdings
    (US_EQUITY | EU_EQUITY | ASIA | CRYPTO), or omit to scan all.
    Returns JSON list sorted by abs(change_pct) descending."""
    data = load_accounts()
    accounts = get_accounts(data)
    if account_id and account_id in accounts:
        symbols = list(accounts[account_id]["holdings"].keys())
    else:
        symbols = [s for a in accounts.values() for s in a["holdings"]]
    return json.dumps({"movers": _get_movers(symbols, top_n=top_n)})


@mcp.tool()
def get_account(account_id: str) -> str:
    """Get full holdings with live prices and P&L for one account.
    account_id: US_EQUITY | EU_EQUITY | ASIA | CRYPTO"""
    data = load_accounts()
    accounts = get_accounts(data)
    acct = accounts.get(account_id)
    if not acct:
        return json.dumps({"error": f"Account {account_id} not found."})
    symbols = list(acct["holdings"].keys())
    prices = get_prices_bulk(symbols)
    positions = []
    for sym, pos in acct["holdings"].items():
        price = prices.get(sym)
        val = (price * pos["quantity"]) if price else None
        cost = pos["avg_cost"] * pos["quantity"]
        positions.append({
            "symbol": sym,
            "quantity": pos["quantity"],
            "avg_cost": pos["avg_cost"],
            "current_price": price,
            "market_value": val,
            "pnl": round(val - cost, 2) if val else None,
            "pnl_pct": round((val - cost) / cost * 100, 2) if val and cost else None,
        })
    return json.dumps({"account_id": account_id, "name": acct["name"], "currency": acct["currency"], "positions": positions})


@mcp.tool()
def get_all_accounts() -> str:
    """Get a summary of all 4 accounts with total values and P&L."""
    data = load_accounts()
    accounts = get_accounts(data)
    all_syms = [s for a in accounts.values() for s in a["holdings"]]
    prices = get_prices_bulk(all_syms)
    summary = {}
    for acct_id, acct in accounts.items():
        total_val = sum((prices.get(s) or 0) * p["quantity"] for s, p in acct["holdings"].items())
        total_cost = sum(p["avg_cost"] * p["quantity"] for p in acct["holdings"].values())
        summary[acct_id] = {
            "name": acct["name"],
            "currency": acct["currency"],
            "total_value": round(total_val, 2),
            "total_pnl": round(total_val - total_cost, 2),
            "holding_count": len(acct["holdings"]),
        }
    return json.dumps(summary)


@mcp.tool()
def add_position(account_id: str, symbol: str, quantity: float) -> str:
    """Add shares to a position (creates it at current price if new).
    account_id: US_EQUITY | EU_EQUITY | ASIA | CRYPTO"""
    data = load_accounts()
    accounts = get_accounts(data)
    if account_id not in accounts:
        return json.dumps({"error": f"Account {account_id} not found."})
    price = get_current_price(symbol)
    if not price:
        return json.dumps({"error": f"Could not fetch price for {symbol}."})
    holdings = accounts[account_id]["holdings"]
    if symbol in holdings:
        old_qty = holdings[symbol]["quantity"]
        old_cost = holdings[symbol]["avg_cost"]
        new_qty = old_qty + quantity
        holdings[symbol] = {"quantity": round(new_qty, 6), "avg_cost": round((old_qty * old_cost + quantity * price) / new_qty, 4)}
    else:
        holdings[symbol] = {"quantity": quantity, "avg_cost": price}
    save_accounts(data)
    return json.dumps({"success": True, "symbol": symbol, "account": account_id, "position": holdings[symbol]})


@mcp.tool()
def remove_position(account_id: str, symbol: str, quantity: Optional[float] = None) -> str:
    """Remove shares from a position. quantity=None removes the entire position.
    account_id: US_EQUITY | EU_EQUITY | ASIA | CRYPTO"""
    data = load_accounts()
    accounts = get_accounts(data)
    if account_id not in accounts:
        return json.dumps({"error": f"Account {account_id} not found."})
    holdings = accounts[account_id]["holdings"]
    if symbol not in holdings:
        return json.dumps({"error": f"{symbol} not in {account_id}."})
    old_qty = holdings[symbol]["quantity"]
    if quantity is None or quantity >= old_qty:
        del holdings[symbol]
        msg = f"Removed entire {symbol} position ({old_qty} units)."
    else:
        holdings[symbol]["quantity"] = round(old_qty - quantity, 6)
        msg = f"Reduced {symbol} by {quantity}. Remaining: {holdings[symbol]['quantity']}."
    save_accounts(data)
    return json.dumps({"success": True, "message": msg})


if __name__ == "__main__":
    print("Finance Tools MCP -> http://localhost:8001/mcp")
    mcp.run(transport="http", host="0.0.0.0", port=8001, path="/mcp")
```

Test the MCP server standalone:
```bash
make install-finance
make run-finance-mcp
# in another terminal:
curl http://localhost:8001/mcp
```

---

## Step 10 — Agentic sub-agent (10 min)

Create the directory:
```bash
mkdir -p agentic/sub_agents/finance_assistant
```

Create `agentic/sub_agents/finance_assistant/config.yml`:

```yaml
agent:
  name: finance_assistant
  description: >
    Analyzes global stock portfolios and live market data. Fetches prices,
    computes P&L, finds biggest movers, and answers open-ended investment
    questions by calling financial data tools.

configuration:
  llm:
    model_group: nebius_agent_llm
  timeout: 90

connections:
  mcp_servers:
    - name: finance_tools
      include_tools:
        - get_price
        - get_prices_bulk_tool
        - get_day_change
        - get_movers
        - get_account
        - get_all_accounts
        - add_position
        - remove_position
```

Create `agentic/flows/finance_help.yml`:

```yaml
flows:
  finance_help:
    description: >
      Answer open-ended portfolio analysis and market research questions that
      need multi-step reasoning. Triggers for: "what are the biggest movers today",
      "give me a market summary", "analyze my portfolio", "which stocks should
      I watch", "how is the market doing", "compare my accounts".
    steps:
      - call: finance_assistant
```

Update `endpoints.yml` — add the finance MCP server inside the `mcp_servers:` block:

```yaml
mcp_servers:
  - name: ops_tools
    url: http://localhost:8000/mcp
    type: http
  - name: finance_tools
    url: http://localhost:8001/mcp
    type: http
```

---

## Step 11 — Train and test Level 2 (15 min)

Open **4 terminals**, all in `starter/`:

**Terminal 0:**
```bash
make run-finance-mcp
```

**Terminal 1:**
```bash
make run-actions
```

**Terminal 2:**
```bash
make train-finance
make run-rasa-finance
```

**Terminal 3:**
```bash
make demo-text
```

Test these phrases:
```
What are the biggest movers in my portfolio today?
Give me a full market summary
Which of my stocks should I be watching?
Compare my US and EU accounts
```

---

## Step 12 — Voice demo (optional, 10 min)

Open `voice/script.py` and replace `USER_TURNS` with:

```python
USER_TURNS = [
    "What's my total portfolio worth right now?",
    "How is my EU account doing?",
    "What's Tesla trading at?",
    "What's my P&L on Apple?",
    "Add 10 shares of NVDA to my US account.",
]
```

Then:
```bash
make generate-audio   # pre-generates the audio clips via Speechmatics
make demo             # full voice loop
```

---

## Gotchas

| Problem | Fix |
|---|---|
| `yfinance` returns `nan` | Market is closed — use `previous_close` fallback (already handled in market_data.py) |
| `EURUSD=X` returns None | Forex markets closed — hardcoded 1.08 fallback already in ActionPortfolioSummary |
| MCP server import error | Run from `starter/` root, not from inside `agentic/` |
| `manage_quantity` slot not filling | Say "add **5** shares" not "add some shares" — LLM needs a number |
| Rasa can't find the flow | Check the flow description is clear and `make train-finance` was run |
| Port 8001 already in use | `lsof -i :8001` to find and kill the process |

---

## What you can ask the finished coworker

```
"What's my total portfolio worth?"
"How is my EU account doing?"
"What's Apple trading at?"
"What's Tesla's price?"
"What's my P&L on Bitcoin?"
"Add 10 shares of NVDA to my US account"
"Remove my Toyota position"
"What are the biggest movers in my portfolio today?"
"Compare my US and EU accounts"
"Which stocks should I be watching?"
```
