# Deterministic tests for the credit officer pause (no model, no server).
import ast
from pathlib import Path
from types import SimpleNamespace

from multi_agent import policy
from multi_agent.data import load_data

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_limits_match_root_config():
    # The multi-agent version must enforce the same policy as the original agent
    tree = ast.parse((REPO_ROOT / "config.py").read_text())
    values = {t.id: ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
              for t in node.targets if isinstance(t, ast.Name) and t.id.isupper()
              and isinstance(node.value, ast.Constant)}
    assert values["AUTO_APPROVE_MAX_AMOUNT"] == policy.AUTO_APPROVE_MAX_AMOUNT
    assert values["MAX_DTI_FOR_AUTO_APPROVE"] == policy.MAX_DTI_FOR_AUTO_APPROVE
    assert values["MIN_CREDIT_SCORE_FOR_AUTO_APPROVE"] == policy.MIN_CREDIT_SCORE_FOR_AUTO_APPROVE


def test_violations_on_demo_applicants():
    data = load_data()
    v = {aid: policy.policy_violations(data["applicants"][aid], data["credit_reports"][aid])
         for aid in ("APP-1001", "APP-1002", "APP-1003", "APP-1004")}
    assert v["APP-1001"] == []
    assert any("credit score" in x for x in v["APP-1002"])
    assert any("loan amount" in x for x in v["APP-1003"])
    assert len(v["APP-1004"]) == 2  # DTI and credit score


def _request(decision, applicant_id):
    # Just the two fields the check reads: the tool call args and the case context
    return SimpleNamespace(tool_call={"args": {"decision": decision}},
                           runtime=SimpleNamespace(context=SimpleNamespace(applicant_id=applicant_id)))


def _from_file(applicant_id):
    # Stand-in for DataService.fetch_file: same data, no server
    data = load_data()
    return data["applicants"][applicant_id], data["credit_reports"][applicant_id]


def test_officer_pause_only_for_unsafe_approvals():
    check = policy.make_needs_credit_officer(SimpleNamespace(current_state="closed"), _from_file)
    assert check(_request("approve", "APP-1001")) is False   # clean file goes through
    assert check(_request("approve", "APP-1003")) is True    # over the loan ceiling -> officer
    assert check(_request("approve", "APP-1004")) is True
    assert check(_request("decline", "APP-1004")) is False   # decline is always safe
    assert check(_request("escalate", "APP-1002")) is False


def test_open_breaker_sends_every_decision_to_officer():
    check = policy.make_needs_credit_officer(SimpleNamespace(current_state="open"), _from_file)
    assert check(_request("approve", "APP-1001")) is True
    assert check(_request("escalate", "APP-1001")) is True


def test_fails_closed_when_the_file_cannot_be_checked():
    # Unknown applicant (or any fetch error): an approval never goes through unreviewed
    check = policy.make_needs_credit_officer(SimpleNamespace(current_state="closed"), _from_file)
    assert check(_request("approve", "APP-9999")) is True
