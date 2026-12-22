# Deterministic tests for the credit officer pause (no model, no server).
from types import SimpleNamespace

import pytest

from multi_agent import policy
from multi_agent.data import load_data



def _file(loan=policy.AUTO_APPROVE_MAX_AMOUNT - 1000, dti=policy.MAX_DTI_FOR_AUTO_APPROVE - 0.01,
          score=policy.MIN_CREDIT_SCORE_FOR_AUTO_APPROVE + 10):
    applicant = {"loan_amount_requested": loan, "annual_income": 120_000, "monthly_debt": 10_000 * dti}
    return applicant, {"credit_score": score}


@pytest.mark.parametrize("breach", [
    {"loan": policy.AUTO_APPROVE_MAX_AMOUNT},  # exactly at the ceiling counts
    {"dti": policy.MAX_DTI_FOR_AUTO_APPROVE + 0.01},
    {"score": policy.MIN_CREDIT_SCORE_FOR_AUTO_APPROVE - 1},
])
def test_each_limit_alone_stops_an_approval(breach):
    assert policy.policy_violations(*_file()) == []
    assert len(policy.policy_violations(*_file(**breach))) == 1
    check = policy.make_needs_credit_officer(SimpleNamespace(current_state="closed"), lambda _: _file(**breach))
    assert check(_request("approve", "APP-0000")) is True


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
