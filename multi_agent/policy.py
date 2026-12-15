# Hard policy limits and the deterministic check behind the credit officer pause.
# Plain Python, not a prompt: the agent cannot reason its way around it.
#
# The three limits are the SAME values as config.py at the repo root. They are
# repeated here (not imported) because config.py builds a Bedrock client on
# import, and the multi-agent version does not depend on AWS. The test
# tests/test_policy.py reads config.py and fails if the two ever drift apart.
from .data import load_data

AUTO_APPROVE_MAX_AMOUNT = 50_000
MAX_DTI_FOR_AUTO_APPROVE = 0.43  # standard qualified-mortgage DTI ceiling
MIN_CREDIT_SCORE_FOR_AUTO_APPROVE = 680


def policy_violations(applicant: dict, credit_report: dict) -> list[str]:
    """Return every hard limit this file breaks (an empty list means none)."""
    violations = []
    loan = applicant["loan_amount_requested"]
    dti = applicant["monthly_debt"] / (applicant["annual_income"] / 12)
    score = credit_report["credit_score"]

    if loan >= AUTO_APPROVE_MAX_AMOUNT:
        violations.append(f"loan amount ${loan:,.0f} >= ${AUTO_APPROVE_MAX_AMOUNT:,.0f} auto-approve ceiling")
    if dti > MAX_DTI_FOR_AUTO_APPROVE:
        violations.append(f"DTI {dti:.2%} exceeds {MAX_DTI_FOR_AUTO_APPROVE:.0%} auto-approve ceiling")
    if score < MIN_CREDIT_SCORE_FOR_AUTO_APPROVE:
        violations.append(f"credit score {score} below {MIN_CREDIT_SCORE_FOR_AUTO_APPROVE} auto-approve floor")
    return violations


def make_needs_credit_officer(breaker, data_loader=load_data):
    """Build the `when` check for submit_decision's human-in-the-loop pause.

    deepagents calls the returned function when the supervisor calls
    submit_decision, BEFORE the tool runs. True = pause for the credit officer,
    False = the decision goes through.

    breaker: the circuit breaker on the MCP data service (gap 2). While it is
    not closed, the data may be incomplete, so every decision goes to a human.
    """

    def needs_credit_officer(request) -> bool:
        if breaker.current_state != "closed":  # data service failing -> a human decides
            return True
        if request.tool_call["args"].get("decision") != "approve":
            return False  # decline / escalate are always safe to record
        applicant_id = request.runtime.context.applicant_id  # set per case (CaseContext)
        data = data_loader()  # check the source data, not the conversation
        applicant = data["applicants"][applicant_id]
        credit = data["credit_reports"][applicant_id]
        return bool(policy_violations(applicant, credit))

    return needs_credit_officer
