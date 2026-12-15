# The case API: FastAPI + API-key roles + rate limiting (slowapi).
#
#   POST /cases                       intake or officer: start a case
#   POST /cases/{case_id}/decisions   officer only: answer a paused case
#   GET  /cases/{case_id}             intake or officer: audit trail from the checkpointer
#
# Run:  python -m multi_agent.api --with-mcp-server
#       (or start python -m multi_agent.mcp_server first and drop the flag)
import argparse
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import APIKeyHeader
from langgraph.types import Command
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from . import settings
from .cases import case_config, final_decision, new_case_id, pending_actions, start_input


# ---------------- Auth: API keys mapped to roles ----------------
def api_keys() -> dict:
    # Demo shortcut: two keys from environment variables (see settings.py)
    return {settings.INTAKE_API_KEY: "intake", settings.OFFICER_API_KEY: "officer"}


api_key_header = APIKeyHeader(name="X-API-Key")  # reads the X-API-Key request header


def require_role(*allowed):
    """FastAPI dependency: 401 for a missing/unknown key, 403 for the wrong role."""

    def check(key: str = Depends(api_key_header)):
        role = api_keys().get(key)
        if role is None:
            raise HTTPException(status_code=401, detail="Invalid API key")
        if role not in allowed:
            raise HTTPException(status_code=403, detail=f"Role '{role}' cannot do this")
        return role

    return check


# ---------------- Request bodies ----------------
class CaseIn(BaseModel):
    applicant_id: str = Field(pattern=r"^APP-\d{4}$")  # rejects malformed IDs with a 422


class DecisionsIn(BaseModel):
    decisions: list[dict]  # one answer per pending action, e.g. {"type": "approve"}


def case_response(case_id: str, result: dict) -> dict:
    """Paused -> what is waiting for approval. Finished with a recorded decision -> completed.
    Finished WITHOUT a decision (e.g. the run hit its model-call limit) -> incomplete,
    so no client treats a case with no recommendation as done."""
    actions = pending_actions(result)
    if actions:
        return {"case_id": case_id, "status": "pending_approval", "pending": actions}
    decision = final_decision(result)
    status = "completed" if decision else "incomplete"
    return {"case_id": case_id, "status": status, "decision": decision, "result": result["messages"][-1].content}


def create_app(system_factory=None) -> FastAPI:
    """Build the API. system_factory() returns an object with .agent and .close()
    (UnderwritingSystem by default; tests pass a stub)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if system_factory is None:
            from .supervisor import UnderwritingSystem  # real models + MCP client

            app.state.system = UnderwritingSystem()
        else:
            app.state.system = system_factory()
        yield
        app.state.system.close()

    app = FastAPI(title="Underwriting Multi-Agent", lifespan=lifespan)
    limiter = Limiter(key_func=get_remote_address)  # rate limit per client IP
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # returns 429

    def agent(request: Request):
        return request.app.state.system.agent

    @app.post("/cases")
    @limiter.limit("10/minute")
    def start_case(request: Request, body: CaseIn, role: str = Depends(require_role("intake", "officer"))):
        case_id = new_case_id(body.applicant_id)
        cfg, ctx = case_config(case_id)
        result = agent(request).invoke(start_input(body.applicant_id), cfg, context=ctx)
        return case_response(case_id, result)

    @app.post("/cases/{case_id}/decisions")
    @limiter.limit("30/minute")
    def decide(request: Request, case_id: str, body: DecisionsIn, role: str = Depends(require_role("officer"))):
        cfg, ctx = case_config(case_id)
        if not agent(request).get_state(cfg).next:  # nothing is paused on this case
            raise HTTPException(status_code=409, detail="Case is not waiting for a decision")
        result = agent(request).invoke(Command(resume={"decisions": body.decisions}), cfg, context=ctx)
        return case_response(case_id, result)

    @app.get("/cases/{case_id}")
    @limiter.limit("5/minute")
    def audit(request: Request, case_id: str, role: str = Depends(require_role("intake", "officer"))):
        # The audit trail comes straight from the checkpointer: plan + every tool result, in order
        state = agent(request).get_state(case_config(case_id)[0])
        if not state.values:
            raise HTTPException(status_code=404, detail="Case not found")
        return {
            "case_id": case_id,
            "waiting_for_approval": bool(state.next),
            "plan": state.values.get("todos", []),
            "tool_results": [{"tool": m.name, "output": m.content}
                             for m in state.values["messages"] if m.type == "tool"],
        }

    return app


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the underwriting case API")
    parser.add_argument("--with-mcp-server", action="store_true",
                        help="also start the MCP data server in this process")
    args = parser.parse_args()
    if args.with_mcp_server:
        from .mcp_server import start_in_background

        start_in_background()
    uvicorn.run(create_app(), host=settings.API_HOST, port=settings.API_PORT, log_level="warning")
