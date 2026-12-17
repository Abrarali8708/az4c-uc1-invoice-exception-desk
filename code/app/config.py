"""Settings read from the environment (code/.env is loaded by __main__)."""
import os
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = CODE_DIR.parent


def data_dir() -> Path:
    """Folder holding data/ and docs/. Set DATA_DIR to point at another copy of the pack."""
    return Path(os.environ.get("DATA_DIR", REPO_DIR)).resolve()


def mock_system_dir() -> Path:
    """Decisions are written to mock_system/ at the root of the repository."""
    return Path(os.environ.get("MOCK_SYSTEM_DIR", REPO_DIR / "mock_system")).resolve()


LOG_DIR = CODE_DIR / "logs"
TRACE_DIR = CODE_DIR / "traces"

# Models: orchestrator on Groq, specialists on Gemini, so the free-plan rate limits are split.
ORCHESTRATOR_MODEL = os.environ.get("ORCHESTRATOR_MODEL", "openai/gpt-oss-120b")
SPECIALIST_MODEL = os.environ.get("SPECIALIST_MODEL", "gemini-2.5-flash")

# Policy numbers (docs/ap_policy.md)
PRICE_TOLERANCE = 0.02          # 3.3: +/- 2%
GST_TOLERANCE_RS = 1.0          # 3.5: within Rs 1
DUPLICATE_DAYS = 7              # 4.1
BANK_CHANGE_DAYS = 30           # 5.1
BANK_CHANGE_MIN_TOTAL = 500000  # 5.1: more than Rs 5,00,000
APPROVAL_PAY_LIMIT = 500000     # 8.2

MAX_RETRIES = 2                 # retries of an agent whose answer fails the check
