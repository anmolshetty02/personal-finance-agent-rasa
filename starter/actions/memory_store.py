"""Cross-session user memory store.

Persists key financial facts, preferences, and decisions per user.
Used by the AI advisor to maintain context across long sessions and restarts.
"""
from __future__ import annotations
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

MEMORY_DIR = Path(".data/memory")
MAX_MEMORIES = 20  # keep last 20 facts per user


def _path(username: str) -> Path:
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    return MEMORY_DIR / f"{username}.json"


def load_memories(username: str) -> List[Dict[str, Any]]:
    p = _path(username)
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_memory(username: str, fact: str, category: str = "general") -> None:
    """Save a single memory fact for a user."""
    memories = load_memories(username)
    memories.append({
        "fact": fact,
        "category": category,
        "timestamp": datetime.now().isoformat(),
    })
    # Keep only the most recent MAX_MEMORIES
    memories = memories[-MAX_MEMORIES:]
    _path(username).write_text(json.dumps(memories, indent=2), encoding="utf-8")


def format_memories_for_prompt(username: str) -> str:
    """Format user memories as a context block for Claude."""
    memories = load_memories(username)
    if not memories:
        return ""
    lines = [f"- [{m['category']}] {m['fact']}" for m in memories[-10:]]
    return "User memory (from past sessions):\n" + "\n".join(lines)


def extract_and_save_memories(username: str, conversation_text: str, advisor_response: str) -> None:
    """Use Claude to extract key facts from a conversation turn and save them."""
    import os
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=200,
            messages=[{
                "role": "user",
                "content": (
                    f"Extract 1-3 key financial facts worth remembering about this user from this exchange. "
                    f"Focus on: goals, risk tolerance, specific tickers they care about, cash needs, decisions made.\n\n"
                    f"User said: {conversation_text}\n"
                    f"Advisor said: {advisor_response}\n\n"
                    f"Return ONLY a JSON array of strings, each a short fact. "
                    f"Example: [\"Interested in SPY for long-term\", \"Needs $5k liquid by June\"] "
                    f"If nothing worth saving, return []."
                )
            }]
        )
        raw = resp.content[0].text.strip()
        facts = json.loads(raw)
        for fact in facts[:3]:
            save_memory(username, str(fact), "ai_extracted")
    except Exception:
        pass  # Memory extraction failure is non-fatal
