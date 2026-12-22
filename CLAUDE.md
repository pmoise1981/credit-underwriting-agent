# CLAUDE.md — project context for AI coding assistants

## What this is

One system: a multi-agent loan underwriter in `multi_agent/` (deepagents supervisor
+ three specialists). Update it in place;
never add a second implementation beside it.

All applicant/credit data is synthetic. No real PII.

## Read these files in this order

1. `multi_agent/settings.py`: models, paths and ports, all from environment variables.
2. `multi_agent/policy.py`: the hard limits (illustrative) and the check behind the
   credit officer pause. Plain Python, not a prompt. This is the safety property.
3. `multi_agent/supervisor.py`: system prompt, rubric, `submit_decision`, graph assembly.
4. `multi_agent/subagents.py`: the specialists and the tools each one gets.
5. `multi_agent/mcp_server.py` / `mcp_client.py`: data tools over MCP, circuit breaker.
6. `multi_agent/cases.py`: runs a case and answers its pauses.
7. `terraform/main.tf` + `deploy.sh`: AWS (Lambda, DynamoDB, S3, Parameter Store).
8. `eval/harness.py`: how the live evals run and score a case.

## Running things

```bash
pip install -r requirements-dev.txt       # requirements.txt is runtime only
python -m pytest multi_agent/tests eval   # offline, free: run after every change
python main.py                            # live demo, needs ANTHROPIC_API_KEY, costs tokens
python eval/eval_agentic.py               # live safety eval (4 cases)
python eval/fair_lending_eval.py          # live fairness eval (24 cases, the most expensive)
```

## Known gotchas

- Current Claude models reject a non-default `temperature`; see `load_model` in `supervisor.py`.
- Model names get retired. A 404 from the API usually means updating `settings.py`.
- Setting `CASES_TABLE` switches `memory.py` from SQLite to DynamoDB; `SECRETS_PATH` loads keys
  from Parameter Store. Table keys must stay `PK`/`SK` (langgraph-checkpoint-aws expects them).
- Never commit Terraform state. Only run `deploy.sh` when the user asks: it creates AWS resources.
- `multi_agent/.state/` remembers borrowers between runs. The evals use throwaway memory.
- Keep the `time.sleep()` pacing in `fair_lending_eval.py`; removing it caused throttling before.
- The default branch is `master`, not `main`.

## What NOT to do

- Never move a hard limit from `policy.py` into a prompt.
- Never let `demographic_group` leave the MCP server; the fairness eval depends on it.
- Don't treat one fairness run (`EVAL_N_REPEATS=1`) as a validated result.
