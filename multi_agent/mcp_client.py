# GAP 1 + GAP 2 — MCP CLIENT with a CIRCUIT BREAKER.
#
# The agent gets its data tools from the MCP server (tools/list) instead of
# defining them itself. Every call to the data service goes through one
# circuit breaker (pybreaker): after 3 failures in a row the breaker opens and
# calls fail fast for 30 seconds instead of hammering a service that is down.
import json
import re
from contextlib import ExitStack
from functools import partial

import pybreaker  # circuit breaker package
from anyio.from_thread import start_blocking_portal  # comes with the mcp package
from langchain_core.tools import ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient

from . import settings


def make_breaker() -> pybreaker.CircuitBreaker:
    return pybreaker.CircuitBreaker(
        fail_max=3,  # open after 3 failures in a row (= 1 try + 2 retries in resilience.py)
        reset_timeout=30,  # stay open 30s, then let one trial call through (half-open)
        exclude=[ToolException],  # "No applicant found" etc. means the server works: don't count it
        name="underwriting-mcp",
    )


def _parse(tool_output) -> dict:
    """The tool result is a JSON object (as text, or inside content blocks); a tool error is not."""
    text = tool_output if isinstance(tool_output, str) else json.dumps(tool_output)
    match = re.search(r"\{.*\}", text, re.S)
    if match is None:
        raise ValueError(f"not a data record: {text[:200]}")
    data = json.loads(match.group(0))
    # content blocks wrap the JSON as a string under "text"
    return json.loads(data["text"]) if isinstance(data.get("text"), str) else data


class DataService:
    """The MCP data tools, ready for a synchronous agent.

    The MCP adapter's tools are async-only, and this agent runs sync
    (agent.invoke, FastAPI sync endpoints). A blocking portal runs one
    background event loop; sync code sends each async tool call through it.

    Attributes:
        tools:   the LangChain tools built from the server's tool list
        by_name: the same tools keyed by name (sub-agents pick theirs from here)
        breaker: the circuit breaker every call goes through
    """

    def __init__(self, url: str = settings.MCP_URL, breaker: pybreaker.CircuitBreaker | None = None):
        self.breaker = breaker or make_breaker()
        self._stack = ExitStack()  # keeps the portal open; close() ends it
        self._portal = self._stack.enter_context(start_blocking_portal())

        # The client: one entry per MCP server (name -> URL + transport)
        client = MultiServerMCPClient({"underwriting": {"url": url, "transport": "streamable_http"}})
        self.tools = self._portal.call(client.get_tools)  # asks the server for its tools

        for t in self.tools:
            t.func = self._sync_call(t)  # give each tool a sync version, so agent.invoke can run it
        self.by_name = {t.name: t for t in self.tools}

    def _sync_call(self, mcp_tool):
        # breaker -> portal -> the tool's async coroutine -> the MCP server
        return lambda **args: self.breaker.call(self._portal.call, partial(mcp_tool.coroutine, **args))

    def fetch_file(self, applicant_id: str) -> tuple[dict, dict]:
        """(applicant profile, credit report) from the MCP server, for the policy check.

        Raises if either is missing (the server returns a tool error, not JSON).
        """
        profile = self.by_name["get_applicant_profile"].invoke({"applicant_id": applicant_id})
        credit = self.by_name["get_credit_report"].invoke({"applicant_id": applicant_id})
        return _parse(profile), _parse(credit)

    def close(self):
        self._stack.close()
