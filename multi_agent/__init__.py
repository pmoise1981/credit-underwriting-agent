# Multi-agent version of the credit underwriting agent (deepagents supervisor +
# specialist sub-agents, loan data served over MCP, resilience middleware,
# human-in-the-loop credit officer, per-borrower memory, FastAPI case API).
#
# It lives beside the original LangGraph ReAct agent (agent.py at the repo root)
# and does not change it: the original agent, its AWS deployment and its CI
# evals keep working as before. See the "Multi-agent version" section of README.md.
