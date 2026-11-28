"""Central configuration. Everything can be overridden with environment variables."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
SOURCE_XLSX = Path(os.getenv("SOURCE_XLSX", DATA_DIR / "source" / "Attendee Dataset.xlsx"))
DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "growth.db"))
FRONTEND_DIR = ROOT / "frontend"

# LLM provider settings. The app picks Claude if an Anthropic key is present,
# otherwise Gemini if a Gemini key is present. LLM_PROVIDER forces one.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "").lower().strip()
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.getenv("CLAUDE_EFFORT", "medium")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "12"))
