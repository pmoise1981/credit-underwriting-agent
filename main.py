# Entry point: run the demo applicants through the underwriting system.
#
#   python main.py                          # scripted credit officer
#   python main.py --interactive            # you answer each pause
#   python main.py --applicants APP-1003    # one case
from multi_agent.run_demo import main

if __name__ == "__main__":
    main()
