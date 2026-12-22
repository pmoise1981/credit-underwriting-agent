# Central settings for the multi-agent version.
# Everything that changes between a laptop and a deployment (file paths, ports,
# model names, API keys) is read from environment variables here, with local
# defaults, so no other module hardcodes them.
import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


# --- Secrets on AWS ---
# With SECRETS_PATH set (deploy.sh / Terraform do this), the keys come from encrypted
# Parameter Store entries named <SECRETS_PATH>/<VARIABLE>.
def load_secrets(path: str) -> None:
    import boto3

    pages = boto3.client("ssm").get_paginator("get_parameters_by_path").paginate(Path=path, WithDecryption=True)
    for page in pages:
        for p in page["Parameters"]:
            os.environ[p["Name"].rsplit("/", 1)[-1]] = p["Value"]
    missing = [k for k in ("ANTHROPIC_API_KEY", "INTAKE_API_KEY", "OFFICER_API_KEY") if not os.environ.get(k)]
    if missing:  # never fall back to the demo keys on a public URL
        raise RuntimeError(f"Missing under {path}: {', '.join(missing)}")


if os.environ.get("SECRETS_PATH"):
    load_secrets(os.environ["SECRETS_PATH"])

# --- Data ---
# Synthetic applicants and credit reports (no real PII).
# The MCP server and the guardrail both read this file.
DATA_FILE = Path(os.environ.get("UNDERWRITING_DATA_FILE", PACKAGE_DIR / "data" / "underwriting_data.json"))

# --- Memory ---
# Folder for the two SQLite files: cases.db (checkpointer, one thread per case)
# and borrowers.db (long-term store, one namespace per borrower).
STATE_DIR = Path(os.environ.get("MULTI_AGENT_STATE_DIR", PACKAGE_DIR / ".state"))
# On AWS, DynamoDB replaces the SQLite files, and S3 holds records too big for DynamoDB.
CASES_TABLE = os.environ.get("CASES_TABLE")
BORROWERS_TABLE = os.environ.get("BORROWERS_TABLE")
CASES_BUCKET = os.environ.get("CASES_BUCKET")

# --- Models (provider:model, as init_chat_model expects) ---
# All Claude by default, so one Anthropic key is enough. The tradeoff: Claude grades
# Claude's work, and there is no backup if Anthropic is down. For an independent grader
# and a cross-provider fallback, set GRADER_MODEL and FALLBACK_MODEL to another
# provider, e.g. openai:gpt-4.1 (needs OPENAI_API_KEY).
MAIN_MODEL = os.environ.get("MAIN_MODEL", "anthropic:claude-sonnet-5-6")
GRADER_MODEL = os.environ.get("GRADER_MODEL", "anthropic:claude-sonnet-5-6")
FALLBACK_MODEL = os.environ.get("FALLBACK_MODEL", "anthropic:claude-sonnet-5-6")


def missing_api_keys() -> list[str]:
    """The API keys the configured models need that are not set."""
    needed = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
    providers = {m.split(":")[0] for m in (MAIN_MODEL, GRADER_MODEL, FALLBACK_MODEL)}
    return sorted(needed[p] for p in providers if p in needed and not os.environ.get(needed[p]))


# --- MCP data server ---
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1")
MCP_PORT = int(os.environ.get("MCP_PORT", "8002"))
# Streamable HTTP endpoint (FastMCP serves it at /mcp by default)
MCP_URL = os.environ.get("MCP_URL", f"http://{MCP_HOST}:{MCP_PORT}/mcp")

# --- Case API ---
API_HOST = os.environ.get("API_HOST", "127.0.0.1")
API_PORT = int(os.environ.get("API_PORT", "8001"))
API_URL = os.environ.get("API_URL", f"http://{API_HOST}:{API_PORT}")  # where api_demo.py finds the API

# Demo shortcut: API keys come from environment variables with demo defaults.
# Two roles: "intake" starts cases, "officer" makes credit decisions.
INTAKE_API_KEY = os.environ.get("INTAKE_API_KEY", "intake-demo-key")
OFFICER_API_KEY = os.environ.get("OFFICER_API_KEY", "officer-demo-key")
