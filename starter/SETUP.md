# Personal Finance Voice Agent — Setup Guide

A voice + text AI agent that answers questions about your personal investment portfolio.
Built on Rasa CALM with Claude as the LLM brain and a custom MCP server for portfolio data.

```
You speak  →  Speechmatics (speech-to-text)
           →  Rasa CALM (conversation routing)
           →  finance_assistant sub-agent (Claude ReAct)
           →  Finance MCP Server (Yahoo Finance + CSV)
           →  Rime (text-to-speech)  →  You hear the answer
```

---

## What you need

| Requirement | Get it |
|---|---|
| Python 3.11 | `brew install python@3.11` |
| `uv` | `brew install uv` |
| Rasa Pro license | https://rasa.com/rasa-pro-developer-edition-license-key-request |
| Anthropic API key | https://console.anthropic.com |
| Speechmatics API key | https://portal.speechmatics.com |
| Rime API key | https://rime.ai |

---

## Step 1 — Clone both repos

```bash
# This repo (Rasa + voice UI)
git clone https://github.com/anmolshetty02/personal-finance-agent-rasa.git

# Finance MCP server (portfolio data + Yahoo Finance)
git clone https://github.com/anmolshetty02/personal-finance-agent.git
```

---

## Step 2 — Set up the finance MCP server

```bash
cd personal-finance-agent

# Create virtual environment with Python 3.11+
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

Add your portfolio data by editing `sample_portfolio.csv`:
```csv
symbol,quantity,cost_basis,purchase_date
AAPL,50,142.50,2023-06-15
MSFT,30,285.00,2023-01-20
GOOGL,10,120.75,2024-02-10
```

Create a `.env` file:
```bash
echo "PORTFOLIO_CSV_PATH=./sample_portfolio.csv" > .env
```

---

## Step 3 — Set up Rasa

```bash
cd personal-finance-agent-rasa/starter

# Create .env with your API keys
cat > .env << 'EOF'
RASA_LICENSE=your_rasa_pro_license_here
ANTHROPIC_API_KEY=your_anthropic_key_here
SPEECHMATICS_API_KEY=your_speechmatics_key_here
RIME_API_KEY=your_rime_key_here
EOF

# Install dependencies
make install
make install-agentic

# Train the model (takes ~2 min)
make train-agentic
```

---

## Step 4 — Start everything (5 terminals)

Open 5 terminal tabs. Run each command and wait for it to say it's ready before the next.

**Terminal 1 — Ops MCP server** (required by Rasa, runs on port 8000)
```bash
cd personal-finance-agent-rasa/starter
make run-mcp
```
Wait for: `Uvicorn running on http://0.0.0.0:8000`

**Terminal 2 — Finance MCP server** (your portfolio data, runs on port 8001)
```bash
cd personal-finance-agent
source venv/bin/activate
python mcp/server_http.py
```
Wait for: `Uvicorn running on http://0.0.0.0:8001`

**Terminal 3 — Rasa action server** (runs on port 5055)
```bash
cd personal-finance-agent-rasa/starter
make run-actions
```
Wait for: `Action endpoint is up and running on http://0.0.0.0:5055`

**Terminal 4 — Rasa** (runs on port 5005)
```bash
cd personal-finance-agent-rasa/starter
make run-rasa-agentic
```
Wait for: `Rasa server is up and running on http://0.0.0.0:5005`

**Terminal 5 — Web UI** (runs on port 8080)
```bash
cd personal-finance-agent-rasa/starter
make run-web
```
Wait for: `Uvicorn running on http://127.0.0.1:8080`

---

## Step 5 — Use it

Open **http://localhost:8080** in your browser.

1. Register or log in with any username/password
2. Click **Chat** and try:
   - *"what is my portfolio worth"*
   - *"show me my AAPL position"*
   - *"am I up or down overall"*
   - *"what is my biggest holding"*
   - *"list all my holdings"*
3. Click **Voice** to speak instead of type

---

## Troubleshooting

**"Sorry, I am having trouble with that"**
The command LLM failed. Check your `ANTHROPIC_API_KEY` is set correctly in `.env`.

**"I'm not trained to help with that"**
The query didn't match any flow. Use phrasing from the examples above.

**Finance questions return no data**
The finance MCP server (Terminal 2) is not running or crashed. Check port 8001:
```bash
curl http://localhost:8001/mcp
```

**Port already in use**
Kill stale processes:
```bash
lsof -ti :5005,5055,8000,8001,8080 | xargs kill -9
```
Then restart all terminals in order.

**Model not found on startup**
Run `make train-agentic` before `make run-rasa-agentic`.
