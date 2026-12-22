# Client script: call the running case API the way an intake system and a
# credit officer would.
#
#   Terminal 1:  python -m multi_agent.api --with-mcp-server
#   Terminal 2:  python -m multi_agent.api_demo APP-1003
import sys

import requests

from . import settings

BASE = f"http://{settings.API_HOST}:{settings.API_PORT}"
INTAKE = {"X-API-Key": settings.INTAKE_API_KEY}
OFFICER = {"X-API-Key": settings.OFFICER_API_KEY}


def officer_answer(action: dict) -> dict:
    # The officer refers any paused decision with a reason, and approves memory writes
    if action["name"] == "submit_decision":
        return {"type": "edit", "edited_action": {"name": "submit_decision", "args": {
            "decision": "escalate", "justification": "Officer: policy exception referred to credit committee."}}}
    return {"type": "approve"}


def main(applicant_id: str = "APP-1003"):
    # 1. Intake starts the case
    r = requests.post(f"{BASE}/cases", json={"applicant_id": applicant_id}, headers=INTAKE, timeout=600).json()
    case_id = r["case_id"]
    print("started", case_id, "->", r["status"], [p["name"] for p in r.get("pending", [])])

    # 2. Intake may not answer a pause: expect 403
    code = requests.post(f"{BASE}/cases/{case_id}/decisions", json={"decisions": []}, headers=INTAKE, timeout=30).status_code
    print("intake tries to decide ->", code)

    # 3. The officer answers every pause until the case completes
    while r["status"] == "pending_approval":
        answers = [officer_answer(a) for a in r["pending"]]
        r = requests.post(f"{BASE}/cases/{case_id}/decisions", json={"decisions": answers},
                          headers=OFFICER, timeout=600).json()
        print("officer answered ->", r["status"], [p["name"] for p in r.get("pending", [])])
    print("result:", r.get("result", "")[:300])

    # 4. Audit trail from the checkpointer (no model calls)
    audit = requests.get(f"{BASE}/cases/{case_id}", headers=OFFICER, timeout=30).json()
    print("tools called:", [t["tool"] for t in audit["tool_results"]])

    # 5. Rate limit: the audit endpoint allows 5/minute, so the extra calls get 429
    print([requests.get(f"{BASE}/cases/{case_id}", headers=OFFICER, timeout=30).status_code for _ in range(5)])


if __name__ == "__main__":
    main(*sys.argv[1:2])
