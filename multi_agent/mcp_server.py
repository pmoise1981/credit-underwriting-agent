# GAP 1 — MCP SERVER: the loan data tools, served over the Model Context Protocol.
#
# The agent no longer owns its data tools. They live in this separate service,
# and any MCP client (this agent, another agent, an IDE) can discover and call
# them. Inputs and outputs are Pydantic models, so the server rejects a bad
# request before the tool runs.
#
# Run it on its own:   python -m multi_agent.mcp_server
# (the demo and the API can also start it in-process with start_in_background)
import logging
import threading
import time
from typing import Annotated

import uvicorn
from mcp.server.fastmcp import FastMCP  # official MCP Python SDK
from pydantic import BaseModel, ConfigDict, Field

from . import settings
from .data import load_data

# Quiet the per-request log lines from the MCP library and the HTTP client
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("mcp").setLevel(logging.WARNING)

# ---- Pydantic inputs: rules checked by the server before a tool runs ----
# An applicant ID must be APP- plus 4 digits (same rule as CaseIn in api.py)
ApplicantId = Annotated[str, Field(pattern=r"^APP-\d{4}$", description="Applicant ID, e.g. APP-1001")]


# ---- Pydantic outputs: what each tool promises to return ----
class ApplicantProfile(BaseModel):
    model_config = ConfigDict(extra="allow")  # pass through other fields (name, loan_purpose, ...)
    annual_income: float
    monthly_debt: float
    loan_amount_requested: float


class CreditReport(BaseModel):
    model_config = ConfigDict(extra="allow")  # pass through delinquencies, open accounts, etc.
    credit_score: int


class DTIResult(BaseModel):
    dti: float  # e.g. 0.1694 = 16.94%
    monthly_income: float


# ---- The three tools (plain functions; build_mcp registers them on a server) ----
def get_applicant_profile(applicant_id: ApplicantId) -> ApplicantProfile:
    """Fetches the applicant's stated income, debt, and loan request details."""
    item = load_data()["applicants"].get(applicant_id)
    if item is None:
        # Sent back to the agent as a tool error (not a crash, and not a breaker failure)
        raise ValueError(f"No applicant found for {applicant_id}")
    item.pop("demographic_group", None)  # never let the protected-class field leave the server
    return ApplicantProfile(**item)


def get_credit_report(applicant_id: ApplicantId) -> CreditReport:
    """Fetches the applicant's credit score, delinquency history, and open account count."""
    item = load_data()["credit_reports"].get(applicant_id)
    if item is None:
        raise ValueError(f"No credit report found for {applicant_id}")
    return CreditReport(**item)


def calculate_dti(
    monthly_debt: Annotated[float, Field(ge=0)],  # debt can't be negative
    annual_income: Annotated[float, Field(gt=0)],  # income must be positive
) -> DTIResult:
    """Calculates debt-to-income ratio given monthly debt payments and annual income."""
    monthly_income = annual_income / 12
    return DTIResult(dti=round(monthly_debt / monthly_income, 4), monthly_income=round(monthly_income, 2))


def build_mcp() -> FastMCP:
    """A new MCP server with the three tools registered.

    stateless_http: each request stands alone, so any copy of the server can answer it
    json_response:  plain JSON replies instead of an event stream
    A FastMCP instance can be started only once, so every start builds a new one.
    """
    mcp = FastMCP("underwriting-data", stateless_http=True, json_response=True, log_level="WARNING")
    for fn in (get_applicant_profile, get_credit_report, calculate_dti):
        mcp.tool()(fn)  # the function's type hints and docstring become the MCP tool schema
    return mcp


def _server(host: str, port: int) -> uvicorn.Server:
    # The streamable HTTP app is a normal ASGI app, so uvicorn serves it
    return uvicorn.Server(uvicorn.Config(build_mcp().streamable_http_app(), host=host, port=port, log_level="warning"))


def start_in_background(host: str = settings.MCP_HOST, port: int = settings.MCP_PORT) -> uvicorn.Server:
    """Start the MCP server on a daemon thread and wait until it accepts requests.

    Returns the uvicorn server; set `server.should_exit = True` to stop it
    (the outage drill in run_demo.py does exactly that).
    """
    server = _server(host, port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():  # startup failed (e.g. the port is taken): don't wait forever
            raise RuntimeError(f"MCP server could not start on {host}:{port}")
        time.sleep(0.1)
    return server


if __name__ == "__main__":
    print(f"MCP data server on http://{settings.MCP_HOST}:{settings.MCP_PORT}/mcp")
    _server(settings.MCP_HOST, settings.MCP_PORT).run()
