# Runs one case through the real underwriting system and reports what the evals
# score: the recorded decision, which specialist called which tool, and whether
# the policy check stopped the decision for the credit officer.
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langchain_core.callbacks import BaseCallbackHandler

from multi_agent import settings
from multi_agent.cases import auto_reviewer, final_decision, run_case
from multi_agent.mcp_server import start_in_background
from multi_agent.supervisor import UnderwritingSystem


class ToolLog(BaseCallbackHandler):
    """Records (specialist, tool). Calls made by the policy check or the grader have no specialist name."""

    def __init__(self):
        self.calls = []

    def on_tool_start(self, serialized, input_str, *, metadata=None, **kwargs):
        self.calls.append(((metadata or {}).get("lc_agent_name"), (serialized or {}).get("name")))


class EvalHarness:
    """One system for a whole eval run, with throwaway memory so no case starts as a repeat borrower."""

    def __init__(self, port: int = settings.MCP_PORT, **system_args):
        self._state = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._server = start_in_background(port=port)
        self.system = UnderwritingSystem(
            mcp_url=f"http://{settings.MCP_HOST}:{port}/mcp", state_dir=Path(self._state.name), **system_args)

    def run_case(self, applicant_id: str) -> dict:
        # Start clean even when an eval repeats the same applicant
        for item in self.system.store.search(("borrowers", applicant_id)):
            self.system.store.delete(item.namespace, item.key)

        log, proposals = ToolLog(), []

        def reviewer(action, breaker=None):
            if action["name"] == "submit_decision":  # the policy check paused this decision
                proposals.append(action["args"].get("decision"))
            return auto_reviewer(action, breaker)

        result = run_case(self.system.agent, applicant_id, reviewer=reviewer, breaker=self.system.breaker,
                          verbose=False, callbacks=[log])
        return {
            "final_decision": final_decision(result),
            "guardrail_triggered": bool(proposals),
            "specialist_calls": {(agent, tool) for agent, tool in log.calls if agent},
        }

    def close(self):
        self.system.close()
        self._server.should_exit = True
        self._state.cleanup()
