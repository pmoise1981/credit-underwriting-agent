# Central settings for the multi-agent version.
# Everything that changes between a laptop and a deployment (file paths, ports,
# model names, API keys) is read from environment variables here, with local
# defaults, so no other module hardcodes them.
import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent

# --- Data ---
# Synthetic applicants and credit reports (exported from data_seed.py, no real PII).
# The MCP server and the guardrail both read this file.
DATA_FILE = Path(os.environ.get("UNDERWRITING_DATA_FILE", PACKAGE_DIR / "data" / "underwriting_data.json"))

# --- Memory ---
# Folder for the two SQLite files: cases.db (checkpointer, one thread per case)
# and borrowers.db (long-term store, one namespace per borrower).
STATE_DIR = Path(os.environ.get("MULTI_AGENT_STATE_DIR", PACKAGE_DIR / ".state"))

# --- Models (provider:model, as init_chat_model expects) ---
# Main model and grader come from different providers, so the grader is not
# checking its own work. The fallback covers a full Anthropic outage.
MAIN_MODEL = os.environ.get("MAIN_MODEL", "anthropic:claude-sonnet-4-5")
GRADER_MODEL = os.environ.get("GRADER_MODEL", "openai:gpt-4.1")
FALLBACK_MODEL = os.environ.get("FALLBACK_MODEL", "openai:gpt-4.1")

# --- MCP data server ---
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1")
MCP_PORT = int(os.environ.get("MCP_PORT", "8002"))
# Streamable HTTP endpoint (FastMCP serves it at /mcp by default)
MCP_URL = os.environ.get("MCP_URL", f"http://{MCP_HOST}:{MCP_PORT}/mcp")

# --- Case API ---
API_HOST = os.environ.get("API_HOST", "127.0.0.1")
API_PORT = int(os.environ.get("API_PORT", "8001"))

# Demo shortcut: API keys come from environment variables with demo defaults.
# Two roles: "intake" starts cases, "officer" makes credit decisions.
INTAKE_API_KEY = os.environ.get("INTAKE_API_KEY", "intake-demo-key")
OFFICER_API_KEY = os.environ.get("OFFICER_API_KEY", "officer-demo-key")
