# Running one case end to end, including the human pauses.
#
# A case can pause for two reasons:
#   1. submit_decision broke a policy limit (or the data service is failing):
#      the credit officer decides, and may edit the decision and its reason
#   2. the supervisor wants to write the borrower's long-term file: approve or reject
# The checkpointer keeps the paused case, so it resumes exactly where it stopped.
import json
import re
import uuid

from langgraph.types import Command

from .memory import CaseContext
from .supervisor import RUBRIC


def new_case_id(applicant_id: str) -> str:
    """The case ID is also the thread ID; the applicant ID is its prefix (APP-1003-3f9a2c1b)."""
    return f"{applicant_id}-{uuid.uuid4().hex[:8]}"


def case_config(case_id: str):
    """(LangGraph config, run-time context) for a case ID."""
    return {"configurable": {"thread_id": case_id}}, CaseContext(case_id.rsplit("-", 1)[0])


def start_input(applicant_id: str) -> dict:
    return {"messages": [{"role": "user", "content": f"Applicant ID: {applicant_id}"}], "rubric": RUBRIC}


def pending_actions(result: dict) -> list[dict]:
    """The actions waiting for a human, or [] if the case is not paused."""
    if "__interrupt__" not in result:
        return []
    return result["__interrupt__"][0].value["action_requests"]


def final_decision(result: dict) -> str | None:
    """The decision that was actually recorded (after any officer edit), read from the tool result."""
    for m in reversed(result.get("messages", [])):
        if getattr(m, "type", None) == "tool" and m.name == "submit_decision":
            # When the officer edits the call, langchain puts a note in front of the tool's
            # JSON output ("...Tool response:\n{...}"), so read the last JSON object.
            found = re.findall(r"\{[^{}]*\}", str(m.content))
            try:
                return json.loads(found[-1]).get("decision") if found else None
            except ValueError:
                return None
    return None


# ---------------- reviewers: who answers a pause ----------------

def interactive_reviewer(action: dict, breaker=None) -> dict:
    """You are the credit officer (and the memory approver), at the keyboard."""
    print(f"\n  PAUSED: {action['name']} {action['args']}")
    if action["name"] == "submit_decision":
        # Keeping 'approve' = granting the exception; the reason goes on record either way
        return {"type": "edit", "edited_action": {"name": "submit_decision", "args": {
            "decision": input("  Final decision (approve/decline/escalate): ").strip(),
            "justification": input("  Officer's reason: ")}}}
    return {"type": "approve"} if input("  Memory write: [a]pprove / [r]eject: ").strip() == "a" else {"type": "reject"}


def auto_reviewer(action: dict, breaker=None) -> dict:
    """Scripted officer for unattended demos: refers every paused decision, approves memory writes."""
    print(f"\n  PAUSED: {action['name']} -> answered by the scripted officer")
    if action["name"] == "submit_decision":
        if breaker is not None and breaker.current_state != "closed":
            reason = "Data service unavailable; referred for manual review."
        else:
            reason = "Policy limit exceeded; referred to the credit committee for an exception decision."
        return {"type": "edit", "edited_action": {"name": "submit_decision", "args": {
            "decision": "escalate", "justification": reason}}}
    return {"type": "approve"}


def run_case(agent, applicant_id: str, reviewer=auto_reviewer, breaker=None, verbose: bool = True,
             callbacks=None) -> dict:
    """Run one case to the end, answering every pause with `reviewer`."""
    case_id = new_case_id(applicant_id)
    cfg, ctx = case_config(case_id)
    if callbacks:
        cfg["callbacks"] = callbacks
    result = agent.invoke(start_input(applicant_id), cfg, context=ctx)
    while actions := pending_actions(result):  # paused: get the human's answers, then resume
        decisions = [reviewer(a, breaker) for a in actions]
        result = agent.invoke(Command(resume={"decisions": decisions}), cfg, context=ctx)

    if verbose:
        for t in result.get("todos", []):  # the plan the supervisor followed
            print(f"  [{t['status']}] {t['content']}")
        print(f"  {applicant_id} -> recorded decision: {final_decision(result)}")
        print(f"  {result['messages'][-1].content}\n" + "=" * 70)
    result["case_id"] = case_id
    return result
