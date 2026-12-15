# Shared fixtures: a real MCP data server on a free port, and a full
# UnderwritingSystem wired to it with scripted fake models (no API keys needed).
import socket
import time

import pytest

from multi_agent.mcp_server import start_in_background
from multi_agent.supervisor import UnderwritingSystem
from multi_agent.tests.fake_llm import ScriptedUnderwriter


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def mcp_server():
    """A real MCP data server for one test; stopped afterwards."""
    port = free_port()
    server = start_in_background(port=port)
    server.url = f"http://127.0.0.1:{port}/mcp"
    yield server
    server.should_exit = True
    time.sleep(0.3)


@pytest.fixture
def make_system(mcp_server, tmp_path):
    """Build an UnderwritingSystem with fake models against the test MCP server."""
    systems = []

    def _make(proposed_decision: str = "approve"):
        system = UnderwritingSystem(
            mcp_url=mcp_server.url,
            state_dir=tmp_path / "state",
            main_model=ScriptedUnderwriter(proposed_decision=proposed_decision),
            grader_model=ScriptedUnderwriter(),
            fallback_model=ScriptedUnderwriter(proposed_decision=proposed_decision),
            retry_initial_delay=0,  # no backoff waits in tests
        )
        systems.append(system)
        return system

    yield _make
    for s in systems:
        s.close()
