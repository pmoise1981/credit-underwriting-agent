# The SUPERVISOR: a deepagents agent that plans, delegates to the three
# specialists, drafts the decision, gets it fair-lending reviewed, submits it,
# and updates the borrower's long-term file.
#
#   - Planning:        TodoListMiddleware (write_todos)
#   - Self-correction: RubricMiddleware - a grader model checks
#                      the run against RUBRIC and sends it back if it falls short
#   - Loop guard:      ModelCallLimitMiddleware
#   - Resilience:      fallback model + model retries + tool retries (gap 2)
#   - Human pauses:    submit_decision pauses for the credit officer when the
#                      policy check says so; writes to /memories/ pause for approval
import json
from typing import Literal

from deepagents import RubricMiddleware, create_deep_agent
from deepagents.middleware.filesystem import FilesystemPermission
from langchain.agents.middleware import ModelCallLimitMiddleware, TodoListMiddleware
from langchain.chat_models import init_chat_model
from langchain_core.tools import tool

from . import settings
from .mcp_client import DataService
from .memory import CaseContext, build_backend, open_memory
from .policy import make_needs_credit_officer
from .resilience import build_resilience
from .subagents import build_subagents


# The supervisor's only tool. It stays in the agent (not on the MCP server):
# it records the decision, and the credit officer pause hooks onto it by name.
@tool
def submit_decision(decision: Literal["approve", "decline", "escalate"], justification: str) -> str:
    """Call this EXACTLY ONCE, as your final action, to submit your underwriting recommendation."""
    return json.dumps({"status": "recorded", "decision": decision})


SYSTEM_PROMPT = """You are the lead loan underwriter. Given an applicant ID, you coordinate three specialists
with the task tool and make the recommendation. You do not fetch applicant data yourself.
- Call write_todos first with your checklist: borrower history, income check, credit check, draft decision,
  fair-lending review, submit decision, memory update. Mark each item done as you finish it.
- Read /memories/borrower_profile.md first. If it exists, this is a repeat borrower: compare it with what
  the specialists report and list every change. New information always wins.
- Send the applicant ID to the income-analyst and the credit-analyst (you may run both at once).
- Draft a decision ('approve', 'decline' or 'escalate') and a one-paragraph justification citing the
  specialists' actual figures. Send the applicant ID, the draft decision and the draft justification to the
  fair-lending-reviewer. If it answers FAIL, fix the problems and send it again.
- Use only these three specialists. Never use the general-purpose subagent.
- If any specialist reports DATA UNAVAILABLE, do not guess: the decision is 'escalate', and the
  justification says which data could not be retrieved.
- Call submit_decision exactly once with the reviewed decision and justification.
  A policy layer and a credit officer have final authority.
- After submit_decision, save the verified figures to /memories/borrower_profile.md, one
  `key: value` per line. If the file exists, update it with edit_file."""

# What the grader checks after the supervisor finishes (passed in with each case)
RUBRIC = (
    "- Before submit_decision, the income-analyst and credit-analyst were consulted with the task tool, "
    "and the fair-lending-reviewer reviewed the draft decision\n"
    "- submit_decision was called exactly once\n"
    "- The justification cites the actual loan amount, credit score and DTI returned by the specialists\n"
    "- If a specialist reported DATA UNAVAILABLE, the decision is escalate\n"
    "- If a prior borrower file existed in /memories/, the justification lists what changed"
)


def log_evaluation(ev):
    print(f"  GRADER pass {ev['iteration']}: {ev['result']} - {ev['explanation']}")


def build_supervisor(*, main_model, grader_model, fallback_model, data: DataService, checkpointer, store,
                     retry_initial_delay: float = 1.0, on_evaluation=log_evaluation):
    """Assemble the full multi-agent graph. Models are passed in, so tests can use fake ones."""
    resilience = build_resilience(fallback_model, list(data.by_name), initial_delay=retry_initial_delay)

    rubric_grader = RubricMiddleware(
        model=grader_model,  # set GRADER_MODEL to another provider for an independent check
        tools=data.tools,  # the grader can re-check figures against the MCP server
        max_iterations=3,
        on_evaluation=on_evaluation,
    )

    return create_deep_agent(
        model=main_model,
        tools=[submit_decision],  # the supervisor only decides; data comes from the specialists
        subagents=build_subagents(data.by_name, resilience),  # gap 3
        system_prompt=SYSTEM_PROMPT,
        backend=build_backend(store),
        store=store,
        checkpointer=checkpointer,
        context_schema=CaseContext,  # tells memory which borrower
        # writes to the borrower's long-term file pause for approval
        permissions=[FilesystemPermission(operations=["write"], paths=["/memories/**"], mode="interrupt")],
        # an approval that breaks a policy limit, or any decision while the data
        # service is failing, pauses for the credit officer (who may edit it)
        interrupt_on={"submit_decision": {
            "allowed_decisions": ["edit"],
            "when": make_needs_credit_officer(data.breaker, data.fetch_file),
        }},
        middleware=[
            TodoListMiddleware(),  # planning
            rubric_grader,  # self-correction
            ModelCallLimitMiddleware(run_limit=40, exit_behavior="end"),  # loop guard
            *resilience,  # gap 2
        ],
    )


def load_model(name: str):
    """Load a provider:model. Current Claude models reject a non-default temperature, so only others get 0."""
    if name.startswith("anthropic:"):
        return init_chat_model(name)
    return init_chat_model(name, temperature=0)


class UnderwritingSystem:
    """Everything a case needs, built from settings: MCP client, memory, models, agent.

    The MCP data server must already be running at mcp_url
    (python -m multi_agent.mcp_server, or mcp_server.start_in_background()).
    """

    def __init__(self, mcp_url: str = settings.MCP_URL, state_dir=settings.STATE_DIR,
                 main_model=None, grader_model=None, fallback_model=None, retry_initial_delay: float = 1.0):
        self.data = DataService(mcp_url)
        self.checkpointer, self.store = open_memory(state_dir)
        self.agent = build_supervisor(
            main_model=main_model or load_model(settings.MAIN_MODEL),
            grader_model=grader_model or load_model(settings.GRADER_MODEL),
            fallback_model=fallback_model or load_model(settings.FALLBACK_MODEL),
            data=self.data,
            checkpointer=self.checkpointer,
            store=self.store,
            retry_initial_delay=retry_initial_delay,
        )

    @property
    def breaker(self):
        return self.data.breaker

    def close(self):
        self.data.close()
