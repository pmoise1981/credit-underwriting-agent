# Entry point: run the four demo applicants through the multi-agent system.
#
#   python -m multi_agent.run_demo                 # scripted credit officer
#   python -m multi_agent.run_demo --interactive   # you answer each pause
#   python -m multi_agent.run_demo --outage-drill  # then stop the data service and watch a case escalate
#
# Needs ANTHROPIC_API_KEY and OPENAI_API_KEY. Starts the MCP data server in this
# process unless --mcp-url points at one that is already running.
import argparse
import os
import sys
import time

from . import settings
from .cases import auto_reviewer, interactive_reviewer, run_case

DEMO_APPLICANTS = {
    "APP-1001": "clean file: should approve with no pause",
    "APP-1002": "660 score, below the 680 floor",
    "APP-1003": "$75K loan, over the $50K ceiling",
    "APP-1004": "DTI ~57% and a 590 score",
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interactive", action="store_true", help="answer each pause at the keyboard")
    parser.add_argument("--mcp-url", help="use an MCP data server that is already running")
    parser.add_argument("--outage-drill", action="store_true",
                        help="after the demo, stop the data server and run APP-1001 again")
    parser.add_argument("--applicants", nargs="*", default=list(DEMO_APPLICANTS), help="which applicants to run")
    args = parser.parse_args(argv)

    missing = [k for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Set {' and '.join(missing)} first (main model is Anthropic; grader and fallback are OpenAI).")

    from .mcp_server import start_in_background
    from .supervisor import UnderwritingSystem

    mcp_server = None
    if args.mcp_url is None:
        mcp_server = start_in_background()
        print(f"MCP data server running at {settings.MCP_URL}")

    system = UnderwritingSystem(mcp_url=args.mcp_url or settings.MCP_URL)
    reviewer = interactive_reviewer if args.interactive else auto_reviewer
    try:
        for applicant_id in args.applicants:
            print(f"\n### {applicant_id}: {DEMO_APPLICANTS.get(applicant_id, '')}")
            run_case(system.agent, applicant_id, reviewer=reviewer, breaker=system.breaker)

        if args.outage_drill:
            if mcp_server is None:
                sys.exit("The outage drill stops the in-process data server; run it without --mcp-url.")
            print("\n### Outage drill: stopping the data service")
            mcp_server.should_exit = True
            time.sleep(1)  # give it a moment to shut down
            run_case(system.agent, "APP-1001", reviewer=reviewer, breaker=system.breaker)
            print("Circuit breaker:", system.breaker.current_state,
                  "| failures in a row:", system.breaker.fail_counter)
    finally:
        system.close()


if __name__ == "__main__":
    main()
