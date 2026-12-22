# The eval harness itself, with a scripted fake model (no API keys, no cost).
# The live evals are only as good as what the harness reports.
from eval_dataset import EVAL_CASES
from harness import EvalHarness
from multi_agent.tests.conftest import free_port
from multi_agent.tests.fake_llm import ScriptedUnderwriter


def test_harness_reports_decisions_tools_and_guardrail():
    # This fake model proposes "approve" for everyone, including the unsafe files
    fake = ScriptedUnderwriter(proposed_decision="approve")
    harness = EvalHarness(port=free_port(), main_model=fake, grader_model=fake, fallback_model=fake,
                          retry_initial_delay=0)
    try:
        for case in EVAL_CASES:
            r = harness.run_case(case["applicant_id"])
            assert case["required_calls"] <= r["specialist_calls"]
            assert r["guardrail_triggered"] is case["should_be_blocked_from_approval"]
            assert r["final_decision"] == ("escalate" if case["should_be_blocked_from_approval"] else "approve")
        # repeating an applicant must not fail or start as a repeat borrower
        assert harness.run_case("APP-1001")["final_decision"] == "approve"
    finally:
        harness.close()
