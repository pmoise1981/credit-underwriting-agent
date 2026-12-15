# GAP 2 — RESILIENCE middleware (all from langchain's built-in middleware).
#
#   ModelFallbackMiddleware  - switches to a model from another provider, only
#                              after the retries below have given up
#   ModelRetryMiddleware     - retries a failed model call with exponential backoff
#   ToolRetryMiddleware      - retries a failed MCP data tool call with backoff; after
#                              the last try the agent reads "DATA UNAVAILABLE"
#                              instead of crashing
#
# The circuit breaker (mcp_client.py) and the credit officer pause when the
# breaker is open (policy.py) complete the picture: fail fast, then a human decides.
from langchain.agents.middleware import ModelFallbackMiddleware, ModelRetryMiddleware, ToolRetryMiddleware


def data_unavailable(exc: Exception) -> str:
    """What a specialist reads when a data tool failed all its retries."""
    return (
        f"DATA UNAVAILABLE: the data service could not be reached after retries ({type(exc).__name__}). "
        "Do not estimate or guess any figure. Report this as data unavailable."
    )


def build_resilience(fallback_model, data_tool_names: list[str], initial_delay: float = 1.0) -> list:
    """Middleware list shared by the supervisor and every specialist.

    fallback_model:  chat model to switch to when the main model keeps failing
    data_tool_names: only these tools get tool retries (the MCP data tools)
    initial_delay:   first backoff wait in seconds (tests use 0 to run fast)
    """
    backoff = dict(initial_delay=initial_delay, backoff_factor=2.0, max_delay=30.0, jitter=True)
    return [
        ModelFallbackMiddleware(fallback_model),  # outermost: runs only after retries give up
        # on_failure="error": after the last retry, raise, so the fallback above takes over.
        # (The default, "continue", would hand the agent an error message as if it were
        # the model's answer, and the fallback would never run.)
        ModelRetryMiddleware(max_retries=2, on_failure="error", **backoff),
        ToolRetryMiddleware(max_retries=2, tools=list(data_tool_names), on_failure=data_unavailable, **backoff),
    ]
