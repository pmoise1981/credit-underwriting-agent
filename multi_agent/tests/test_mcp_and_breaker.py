# The MCP data server and the circuit breaker, against a real server (no model).
import time

import pybreaker
import pytest

from multi_agent.mcp_client import DataService
from multi_agent.tests.fake_llm import _json_in


def test_tools_come_from_the_server(mcp_server):
    data = DataService(mcp_server.url)
    try:
        assert set(data.by_name) == {"get_applicant_profile", "get_credit_report", "calculate_dti"}
        profile = _json_in(data.by_name["get_applicant_profile"].invoke({"applicant_id": "APP-1003"}))
        assert profile["loan_amount_requested"] == 75000
        assert "demographic_group" not in profile  # protected field never leaves the server
        dti = _json_in(data.by_name["calculate_dti"].invoke({"monthly_debt": 1200, "annual_income": 85000}))
        assert dti["dti"] == 0.1694
    finally:
        data.close()


def test_fetch_file_reads_the_source_of_record(mcp_server):
    data = DataService(mcp_server.url)
    try:
        applicant, credit = data.fetch_file("APP-1003")
        assert applicant["loan_amount_requested"] == 75000 and credit["credit_score"] == 780
        with pytest.raises(Exception):
            data.fetch_file("APP-9999")  # missing applicant -> error, so the policy check fails closed
    finally:
        data.close()


def test_unknown_applicant_is_a_tool_error_not_an_outage(mcp_server):
    data = DataService(mcp_server.url)
    try:
        for _ in range(5):
            out = data.by_name["get_credit_report"].invoke({"applicant_id": "APP-9999"})
            assert "No credit report found" in str(out)
        assert data.breaker.current_state == "closed"  # the server answered, so no failure counted
    finally:
        data.close()


def test_breaker_opens_when_the_server_goes_down(mcp_server):
    data = DataService(mcp_server.url)
    try:
        mcp_server.should_exit = True  # outage
        time.sleep(0.5)
        tool = data.by_name["get_credit_report"]
        for _ in range(3):
            with pytest.raises(Exception):
                tool.invoke({"applicant_id": "APP-1001"})
        assert data.breaker.current_state == "open"
        with pytest.raises(pybreaker.CircuitBreakerError):  # now it fails fast, without calling the server
            tool.invoke({"applicant_id": "APP-1001"})
    finally:
        data.close()
