# The case API (auth, roles, validation, officer flow, audit, rate limit),
# running the full multi-agent graph with scripted fake models.
from fastapi.testclient import TestClient

from multi_agent.api import create_app

INTAKE = {"X-API-Key": "intake-demo-key"}
OFFICER = {"X-API-Key": "officer-demo-key"}


def test_api_flow(make_system):
    with TestClient(create_app(system_factory=lambda: make_system("approve"))) as client:
        # Auth and validation, before any model call
        assert client.post("/cases", json={"applicant_id": "APP-1003"}).status_code == 401  # no key
        assert client.post("/cases", json={"applicant_id": "APP-1003"},
                           headers={"X-API-Key": "wrong"}).status_code == 401
        assert client.post("/cases", json={"applicant_id": "bad-id"}, headers=INTAKE).status_code == 422

        # 1. Intake starts APP-1003 -> pauses for the credit officer ($75K > $50K ceiling)
        r = client.post("/cases", json={"applicant_id": "APP-1003"}, headers=INTAKE).json()
        assert r["status"] == "pending_approval"
        assert [p["name"] for p in r["pending"]] == ["submit_decision"]
        case_id = r["case_id"]

        # 2. Intake may not decide -> 403
        assert client.post(f"/cases/{case_id}/decisions", json={"decisions": []},
                           headers=INTAKE).status_code == 403

        # 3. Officer refers the exception with a reason -> next pause is the memory write
        r = client.post(f"/cases/{case_id}/decisions", headers=OFFICER, json={"decisions": [
            {"type": "edit", "edited_action": {"name": "submit_decision", "args": {
                "decision": "escalate", "justification": "Referred to credit committee."}}}]}).json()
        assert [p["name"] for p in r["pending"]] == ["write_file"]

        # 4. Officer approves the memory write -> case completes
        r = client.post(f"/cases/{case_id}/decisions", headers=OFFICER, json={"decisions": [{"type": "approve"}]}).json()
        assert r["status"] == "completed"
        assert r["decision"] == "escalate"  # the officer's edit is what was recorded

        # Nothing is paused any more -> 409
        assert client.post(f"/cases/{case_id}/decisions", headers=OFFICER,
                           json={"decisions": [{"type": "approve"}]}).status_code == 409

        # 5. Audit trail from the checkpointer
        audit = client.get(f"/cases/{case_id}", headers=OFFICER).json()
        assert audit["waiting_for_approval"] is False
        assert [t["tool"] for t in audit["tool_results"]].count("task") == 3
        assert client.get("/cases/APP-9999-deadbeef", headers=OFFICER).status_code == 404

        # 6. Rate limit: audit allows 5/minute -> calls past the limit get 429
        codes = [client.get(f"/cases/{case_id}", headers=OFFICER).status_code for _ in range(6)]
        assert codes[-1] == 429


def test_run_without_a_decision_is_incomplete():
    # e.g. the supervisor hit its model-call limit before submit_decision
    from langchain_core.messages import AIMessage

    from multi_agent.api import case_response

    r = case_response("APP-1001-abc", {"messages": [AIMessage(content="Model call limit reached.")]})
    assert r["status"] == "incomplete" and r["decision"] is None
