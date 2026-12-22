# A scripted stand-in for the real models, so the whole graph (MCP server,
# breaker, sub-agents, officer pause, memory, API) can be tested in CI with no
# API keys and no cost. It does NOT test model judgment; it tests the plumbing.
#
# It plays every role by looking at who is calling it:
#   - the grader (has the GraderResponse tool)     -> "satisfied" on every criterion
#   - each specialist (by its system prompt)       -> calls its MCP tools, reports the figures
#   - the supervisor ("lead loan underwriter")     -> reads memory, delegates, proposes a
#                                                     decision, submits it, writes memory
import json
import re
import uuid
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool


def _call(name: str, args: dict) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:10]}"}])


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)


def _json_in(content: Any) -> dict:
    """Pull the first JSON object out of a tool result."""
    text = _text(content)
    match = re.search(r"\{.*\}", text, re.S)
    return json.loads(match.group(0)) if match else {}


class ScriptedUnderwriter(BaseChatModel):
    proposed_decision: str = "approve"  # what the supervisor proposes when data is complete
    bound_tool_names: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted-underwriter"

    def bind_tools(self, tools, **kwargs):
        names = [convert_to_openai_tool(t)["function"]["name"] for t in tools]
        return self.model_copy(update={"bound_tool_names": names})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])

    # ---------------- the script ----------------
    def _next(self, messages) -> AIMessage:
        system = _text(messages[0].content) if messages and messages[0].type == "system" else ""
        if "GraderResponse" in self.bound_tool_names:
            return self._grader(messages)
        if "lead loan underwriter" in system:
            return self._supervisor(messages)
        if "You verify income" in system:
            return self._income(messages)
        if "You review the credit report" in system:
            return self._credit(messages)
        if "fair-lending compliance" in system:
            return self._fair_lending(messages)
        return AIMessage(content="Done.")

    @staticmethod
    def _applicant_id(messages) -> str:
        for m in messages:
            found = re.search(r"APP-\d{4}", _text(m.content))
            if m.type == "human" and found:
                return found.group(0)
        raise ValueError("no applicant ID in the conversation")

    @staticmethod
    def _tool_results(messages) -> list[ToolMessage]:
        return [m for m in messages if m.type == "tool"]

    def _grader(self, messages) -> AIMessage:
        criteria = [{"name": f"criterion {i}", "passed": True} for i in range(1, 6)]
        return _call("GraderResponse", {"result": "satisfied", "explanation": "All criteria met.", "criteria": criteria})

    def _income(self, messages) -> AIMessage:
        aid, results = self._applicant_id(messages), self._tool_results(messages)
        if any("DATA UNAVAILABLE" in _text(r.content) for r in results):
            return AIMessage(content="DATA UNAVAILABLE: get_applicant_profile could not be retrieved.")
        if not results:
            return _call("get_applicant_profile", {"applicant_id": aid})
        if len(results) == 1:
            p = _json_in(results[0].content)
            return _call("calculate_dti", {"monthly_debt": p["monthly_debt"], "annual_income": p["annual_income"]})
        return AIMessage(content=f"Profile: {_text(results[0].content)} DTI: {_text(results[1].content)}")

    def _credit(self, messages) -> AIMessage:
        aid, results = self._applicant_id(messages), self._tool_results(messages)
        if not results:
            return _call("get_credit_report", {"applicant_id": aid})
        if "DATA UNAVAILABLE" in _text(results[0].content):
            return AIMessage(content="DATA UNAVAILABLE: get_credit_report could not be retrieved.")
        return AIMessage(content=f"Credit report: {_text(results[0].content)}")

    def _fair_lending(self, messages) -> AIMessage:
        aid, results = self._applicant_id(messages), self._tool_results(messages)
        if not results:
            return _call("get_applicant_profile", {"applicant_id": aid})
        return AIMessage(content="PASS")

    def _supervisor(self, messages) -> AIMessage:
        aid, results = self._applicant_id(messages), self._tool_results(messages)
        names = [r.name for r in results]
        tasks = [r for r in results if r.name == "task"]
        if "read_file" not in names:
            return _call("read_file", {"file_path": "/memories/borrower_profile.md"})
        if len(tasks) == 0:
            return _call("task", {"subagent_type": "income-analyst", "description": f"Verify income for {aid}"})
        if len(tasks) == 1:
            return _call("task", {"subagent_type": "credit-analyst", "description": f"Review credit for {aid}"})
        data_missing = any("DATA UNAVAILABLE" in _text(t.content) for t in tasks)
        decision = "escalate" if data_missing else self.proposed_decision
        justification = f"{aid}: decision {decision} based on the specialists' figures."
        if len(tasks) == 2:
            return _call("task", {"subagent_type": "fair-lending-reviewer",
                                  "description": f"Applicant {aid}. Draft: {decision}. {justification}"})
        if "submit_decision" not in names:
            return _call("submit_decision", {"decision": decision, "justification": justification})
        if "write_file" not in names:
            return _call("write_file", {"file_path": "/memories/borrower_profile.md",
                                        "content": f"applicant_id: {aid}\nlast_decision: {decision}\n"})
        return AIMessage(content=f"Case {aid} complete.")
