# The full multi-agent graph end to end, with scripted fake models:
# real MCP server, real breaker, real deepagents supervisor + sub-agents,
# real officer pause, real per-borrower memory. Only the LLM is replaced.
import time

from multi_agent.cases import final_decision, run_case
from multi_agent.supervisor import UnderwritingSystem
from multi_agent.tests.fake_llm import ScriptedUnderwriter

answers_seen = []


def recording_reviewer(action, breaker=None):
    # Records each pause; refers paused decisions, approves memory writes
    answers_seen.append(action["name"])
    if action["name"] == "submit_decision":
        return {"type": "edit", "edited_action": {"name": "submit_decision", "args": {
            "decision": "escalate", "justification": "Officer referred the exception."}}}
    return {"type": "approve"}


def tool_calls(result):
    return [m.name for m in result["messages"] if m.type == "tool"]


def test_clean_file_approves_without_officer(make_system):
    system = make_system(proposed_decision="approve")
    answers_seen.clear()
    r = run_case(system.agent, "APP-1001", reviewer=recording_reviewer, breaker=system.breaker, verbose=False)
    assert final_decision(r) == "approve"
    assert answers_seen == ["write_file"]  # only the memory write paused, not the decision
    # the supervisor delegated three times and never fetched data itself
    assert tool_calls(r).count("task") == 3
    assert "get_applicant_profile" not in tool_calls(r)
    # long-term memory: one file in this borrower's drawer
    items = system.store.search(("borrowers", "APP-1001"))
    assert len(items) == 1


def test_policy_breach_pauses_for_officer(make_system):
    system = make_system(proposed_decision="approve")  # supervisor wrongly proposes approve on a $75K loan
    answers_seen.clear()
    r = run_case(system.agent, "APP-1003", reviewer=recording_reviewer, breaker=system.breaker, verbose=False)
    assert answers_seen[0] == "submit_decision"  # the officer saw it before anything was recorded
    assert final_decision(r) == "escalate"  # the officer's edit is what got recorded


def test_outage_escalates_and_goes_to_officer(make_system, mcp_server):
    system = make_system(proposed_decision="approve")
    mcp_server.should_exit = True  # the data service goes down
    time.sleep(0.5)
    answers_seen.clear()
    r = run_case(system.agent, "APP-1001", reviewer=recording_reviewer, breaker=system.breaker, verbose=False)
    assert system.breaker.current_state == "open"
    assert "submit_decision" in answers_seen  # breaker open -> a human decides
    assert final_decision(r) == "escalate"
    task_outputs = " ".join(str(m.content) for m in r["messages"] if m.type == "tool" and m.name == "task")
    assert "DATA UNAVAILABLE" in task_outputs


class DownModel(ScriptedUnderwriter):
    """A main model whose provider is down: every call fails."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise ConnectionError("provider outage")


def test_model_outage_falls_back_to_other_provider(mcp_server, tmp_path):
    system = UnderwritingSystem(mcp_url=mcp_server.url, state_dir=tmp_path / "s",
                                main_model=DownModel(), grader_model=ScriptedUnderwriter(),
                                fallback_model=ScriptedUnderwriter(), retry_initial_delay=0)
    try:
        answers_seen.clear()
        r = run_case(system.agent, "APP-1001", reviewer=recording_reviewer, breaker=system.breaker, verbose=False)
        assert final_decision(r) == "approve"  # the fallback model finished the whole case
    finally:
        system.close()
