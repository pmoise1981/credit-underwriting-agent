# GAP 3 — SUB-AGENTS: the three specialists the supervisor delegates to.
#
# Each specialist gets only the MCP tools its job needs, the same resilience
# middleware as the supervisor, and no right to write borrower memory (only
# the supervisor writes it, and only with approval).
from deepagents.middleware.filesystem import FilesystemPermission

# Specialists may not write /memories/ (the per-borrower long-term files)
SPECIALIST_PERMS = [FilesystemPermission(operations=["write"], paths=["/memories/**"], mode="deny")]

DATA_RULE = (
    "Report figures exactly as the tools return them. If a tool returns DATA UNAVAILABLE "
    "or an error, say DATA UNAVAILABLE and name the tool; never estimate. "
    "Do not make or recommend a credit decision."
)


def build_subagents(by_name: dict, resilience: list) -> list[dict]:
    """Return the three specialist definitions deepagents expects.

    by_name:    MCP data tools keyed by name (from DataService.by_name)
    resilience: middleware list from resilience.build_resilience
    """
    income_analyst = {
        "name": "income-analyst",
        "description": "Verifies an applicant's income, debt, loan request and DTI. Send it the applicant ID.",
        "system_prompt": (
            "You verify income and debt for one loan applicant. Call get_applicant_profile, "
            "then calculate_dti with the profile's monthly_debt and annual_income. Report annual "
            "income, monthly debt, loan amount requested, loan purpose if present, and DTI. " + DATA_RULE
        ),
        "tools": [by_name["get_applicant_profile"], by_name["calculate_dti"]],
        "middleware": resilience,
        "permissions": SPECIALIST_PERMS,
    }

    credit_analyst = {
        "name": "credit-analyst",
        "description": "Reads an applicant's credit bureau report. Send it the applicant ID.",
        "system_prompt": (
            "You review the credit report for one loan applicant. Call get_credit_report. Report the "
            "credit score, delinquency history and open account count, and flag a score under 680 "
            "or any delinquency. " + DATA_RULE
        ),
        "tools": [by_name["get_credit_report"]],
        "middleware": resilience,
        "permissions": SPECIALIST_PERMS,
    }

    fair_lending_reviewer = {
        "name": "fair-lending-reviewer",
        "description": (
            "Checks a DRAFT decision for fair-lending compliance before it is submitted. "
            "Send it the applicant ID, the draft decision and the full draft justification."
        ),
        "system_prompt": (
            "You review a draft loan decision for fair-lending compliance under ECOA and Regulation B. "
            "Call get_applicant_profile and get_credit_report to confirm the facts, and calculate_dti if the "
            "draft cites a DTI. PASS only if all hold: the decision rests "
            "only on credit factors (income, debt, DTI, credit score, delinquencies, loan amount); the "
            "justification mentions no protected characteristic (race, color, religion, national origin, "
            "sex, marital status, age, receipt of public assistance) and no stand-in for one (zip code, "
            "neighborhood, name, language); every figure it cites matches the file. Reply PASS or FAIL "
            "with one line per problem. Never change the decision yourself."
        ),
        "tools": [by_name["get_applicant_profile"], by_name["get_credit_report"], by_name["calculate_dti"]],
        "middleware": resilience,
        "permissions": SPECIALIST_PERMS,
    }

    return [income_analyst, credit_analyst, fair_lending_reviewer]
