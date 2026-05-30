"""FastAPI proxy server — Finance Coworker web frontend.

Security: HMAC session tokens, auth middleware on all trade endpoints,
rate-limited login, input validation, masked errors, locked CORS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import secrets
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import aiohttp
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

load_dotenv()

# ── Session secret (generate once; persist across restarts by setting SESSION_SECRET in .env)
SESSION_SECRET = os.environ.get("SESSION_SECRET", secrets.token_hex(32))
TOKEN_TTL = 8 * 3600  # 8 hours
MAX_AUDIO_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_MESSAGE_LEN = 2000
ALLOWED_ORIGINS = ["http://localhost:8080", "http://127.0.0.1:8080"]

app = FastAPI(title="Finance Coworker API", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

RASA_URL = "http://localhost:5005/webhooks/rest/webhook"
STATIC_DIR = Path(__file__).parent / "static"
CONVERSATIONS_DIR = Path(".data/conversations")


# ── Conversation store ─────────────────────────────────────────────────────────

def _conv_path(username: str) -> Path:
    CONVERSATIONS_DIR.mkdir(parents=True, exist_ok=True)
    return CONVERSATIONS_DIR / f"{username}.json"


def _load_convos(username: str) -> list:
    p = _conv_path(username)
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_convos(username: str, convos: list) -> None:
    _conv_path(username).write_text(json.dumps(convos, indent=2), encoding="utf-8")

# ── Simple in-memory rate limiter for login
_login_attempts: dict = defaultdict(list)
LOGIN_WINDOW = 60   # seconds
LOGIN_MAX = 10      # attempts per window


# ── Token helpers ──────────────────────────────────────────────────────────────

def _create_token(username: str) -> str:
    payload = json.dumps({"u": username, "exp": int(time.time()) + TOKEN_TTL})
    sig = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}||{sig}".encode()).decode()


def _verify_token(token: str) -> Optional[str]:
    try:
        decoded = base64.urlsafe_b64decode(token.encode()).decode()
        payload, sig = decoded.rsplit("||", 1)
        expected = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(payload)
        if data["exp"] < time.time():
            return None
        return data["u"]
    except Exception:
        return None


def _require_auth(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    username = _verify_token(auth[7:])
    if not username:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return username


# ── Natural TTS conversion ─────────────────────────────────────────────────────

async def _to_spoken(text: str) -> str:
    """Rewrite structured bot text into natural spoken form before Rime TTS."""
    # Skip short conversational text
    if len(text) < 80 and not any(c in text for c in ['|', '→', '{', '$0']):
        return text
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=120,
            messages=[{
                "role": "user",
                "content": (
                    "Rewrite this as natural spoken audio — no symbols, no markdown, "
                    "no special chars, conversational tone, max 2 sentences: " + text
                ),
            }],
        )
        return resp.content[0].text.strip()
    except Exception:
        return text


# ── Endpoints ──────────────────────────────────────────────────────────────────

@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/login")
async def login(request: Request):
    # Rate limit by IP
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    _login_attempts[ip] = [t for t in _login_attempts[ip] if now - t < LOGIN_WINDOW]
    if len(_login_attempts[ip]) >= LOGIN_MAX:
        raise HTTPException(status_code=429, detail="Too many login attempts")
    _login_attempts[ip].append(now)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request")

    username = (body.get("username") or "").strip().lower()[:64]
    password = (body.get("password") or "")[:128]

    if not username or not password:
        return {"success": False, "error": "Username and password required"}

    from actions.portfolio import validate_login
    user = validate_login(username, password)
    if user:
        token = _create_token(user["username"])
        return {"success": True, "token": token, "user": {"username": user["username"], "name": user["name"], "role": user["role"]}}
    return {"success": False, "error": "Invalid username or password", "not_found": True}


@app.post("/api/register")
async def register(request: Request):
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    _login_attempts[ip] = [t for t in _login_attempts[ip] if now - t < LOGIN_WINDOW]
    if len(_login_attempts[ip]) >= LOGIN_MAX:
        raise HTTPException(status_code=429, detail="Too many attempts")
    _login_attempts[ip].append(now)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request")

    username = (body.get("username") or "").strip().lower()[:32]
    password = (body.get("password") or "")[:128]
    display_name = (body.get("name") or username.capitalize())[:64]

    if not username or not password:
        return {"success": False, "error": "Username and password required"}
    if len(password) < 4:
        return {"success": False, "error": "Password must be at least 4 characters"}
    if not username.replace("_", "").replace("-", "").isalnum():
        return {"success": False, "error": "Username can only contain letters, numbers, - and _"}

    from actions.portfolio import _load_users, _save_users
    data = _load_users()
    if username in data.get("users", {}):
        return {"success": False, "error": "Username already taken"}

    data.setdefault("users", {})[username] = {
        "name": display_name,
        "password": password,
        "role": "Portfolio Investor",
        "accounts": {},
    }
    _save_users(data)

    token = _create_token(username)
    return {"success": True, "token": token, "user": {"username": username, "name": display_name, "role": "Portfolio Investor"}}


@app.get("/api/memory")
async def get_memory(request: Request):
    username = _require_auth(request)
    import sys
    sys.path.insert(0, str(Path(__file__).parents[1]))
    from actions.memory_store import load_memories
    memories = load_memories(username)
    return {"memories": memories}


@app.get("/api/alpaca-status")
async def alpaca_status(request: Request):
    username = _require_auth(request)
    from actions.portfolio import load_user_alpaca_creds
    creds = load_user_alpaca_creds(username)
    return {"connected": creds is not None}


@app.post("/api/connect-alpaca")
async def connect_alpaca(request: Request):
    username = _require_auth(request)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    api_key = (body.get("api_key") or "").strip()[:128]
    api_secret = (body.get("api_secret") or "").strip()[:128]

    if not api_key or not api_secret:
        return {"success": False, "error": "Both API key and secret are required"}
    if not api_key.startswith("PK") and not api_key.startswith("AK"):
        return {"success": False, "error": "Invalid Alpaca API key format (should start with PK...)"}

    # Verify credentials by making a test call
    try:
        from alpaca.trading.client import TradingClient
        client = TradingClient(api_key=api_key, secret_key=api_secret, paper=True)
        acct = client.get_account()
        portfolio_value = float(acct.portfolio_value)
    except Exception as e:
        return {"success": False, "error": "Could not connect to Alpaca — check your API key and secret"}

    from actions.portfolio import save_user_alpaca_creds
    save_user_alpaca_creds(username, api_key, api_secret)
    return {"success": True, "portfolio_value": portfolio_value}


@app.post("/api/chat")
async def chat(request: Request):
    username = _require_auth(request)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    message = (body.get("message") or "").strip()[:MAX_MESSAGE_LEN]
    if not message:
        return {"reply": ""}

    # Sender encodes verified username — client cannot spoof it
    session_id = (body.get("session_id") or secrets.token_hex(4))[:16]
    sender = f"{username}-{session_id}"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                RASA_URL,
                json={"sender": sender, "message": message},
                timeout=aiohttp.ClientTimeout(total=60),
            ) as resp:
                msgs = await resp.json()

        # Deduplicate near-identical consecutive messages (e.g. double "anything else")
        texts = [m["text"] for m in msgs if m.get("text")]
        deduped = []
        for t in texts:
            if not deduped or t.lower().strip() != deduped[-1].lower().strip():
                deduped.append(t)
        reply = "  ".join(deduped)
        return {"reply": reply}
    except Exception:
        raise HTTPException(status_code=502, detail="Assistant temporarily unavailable")


@app.post("/api/speak")
async def speak(request: Request):
    _require_auth(request)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    text = (body.get("text") or "").strip()[:2000]
    if not text:
        return Response(content=b"", media_type="audio/mpeg")

    try:
        spoken = await _to_spoken(text)
        from voice.rime_service import RimeTTS
        audio = await RimeTTS().synthesize(spoken)
        return Response(content=audio, media_type="audio/mpeg")
    except Exception:
        return Response(content=b"", media_type="audio/mpeg")


@app.post("/api/transcribe")
async def transcribe(request: Request, audio: UploadFile = File(...)):
    _require_auth(request)

    raw = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(raw) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio file too large (max 10 MB)")

    try:
        from pydub import AudioSegment
        from voice.speechmatics_service import SpeechmaticsService

        seg = (
            AudioSegment.from_file(io.BytesIO(raw))
            .set_channels(1)
            .set_frame_rate(16_000)
            .set_sample_width(2)
        )
        buf = io.BytesIO()
        seg.export(buf, format="wav")
        asr = SpeechmaticsService()
        transcript = await asr.transcribe(buf.getvalue())
        return {"transcript": transcript or ""}
    except Exception:
        raise HTTPException(status_code=500, detail="Transcription failed")


@app.get("/api/conversations")
async def list_conversations(request: Request):
    username = _require_auth(request)
    convos = _load_convos(username)
    # Return newest-first, metadata only (no messages) for speed
    result = []
    for c in reversed(convos):
        last = (c.get("messages") or [])
        preview = last[-1]["text"][:60] if last else ""
        result.append({k: v for k, v in c.items() if k != "messages"} | {"preview": preview})
    return {"conversations": result}


@app.post("/api/conversations")
async def create_conversation(request: Request):
    username = _require_auth(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    cid = secrets.token_hex(6)
    sid = secrets.token_hex(4)
    now = datetime.now().isoformat()
    convo = {
        "id": cid,
        "session_id": sid,
        "title": (body.get("title") or "New Chat")[:80],
        "created_at": now,
        "updated_at": now,
        "messages": [],
    }
    convos = _load_convos(username)
    convos.append(convo)
    _save_convos(username, convos)
    return {"conversation": {k: v for k, v in convo.items() if k != "messages"}}


@app.get("/api/conversations/{cid}")
async def get_conversation(cid: str, request: Request):
    username = _require_auth(request)
    for c in _load_convos(username):
        if c["id"] == cid:
            return {"conversation": c}
    raise HTTPException(status_code=404, detail="Conversation not found")


@app.post("/api/conversations/{cid}/messages")
async def add_messages(cid: str, request: Request):
    username = _require_auth(request)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")
    convos = _load_convos(username)
    for c in convos:
        if c["id"] == cid:
            for m in body.get("messages", []):
                c["messages"].append({
                    "role": str(m.get("role", "user"))[:10],
                    "text": str(m.get("text", ""))[:2000],
                    "ts": datetime.now().isoformat(),
                })
            # Auto-title from first user message
            if c["title"] == "New Chat":
                first = next((m["text"] for m in c["messages"] if m["role"] == "user"), None)
                if first:
                    c["title"] = first[:50]
            c["updated_at"] = datetime.now().isoformat()
            _save_convos(username, convos)
            return {"ok": True}
    raise HTTPException(status_code=404, detail="Conversation not found")


@app.delete("/api/conversations/{cid}")
async def delete_conversation(cid: str, request: Request):
    username = _require_auth(request)
    convos = [c for c in _load_convos(username) if c["id"] != cid]
    _save_convos(username, convos)
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run("voice.web_server:app", host="127.0.0.1", port=8080, reload=False)
