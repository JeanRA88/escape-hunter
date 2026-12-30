"""
REVIEW one file with Escape Hunter and see what each agent did.

Use, from the repository root:
    python -m hunter.review app/contacts_read.py
    python -m hunter.review app/contacts_read.py --flow langchain
    python -m hunter.review app/contacts_read.py --flow strands
    python -m hunter.review app/formatting.py --no-early-exits

The files that can be reviewed are in cases/repo/app/.
Ollama has to be running. The first run waits a few seconds while the model loads.
"""
import argparse
import importlib
import sys

from hunter import common

FLOWS = {"langgraph": "hunter.flow_langgraph", "langchain": "hunter.flow_langchain", "strands": "hunter.flow_strands"}


def main():
    p = argparse.ArgumentParser(description="Review one file with the six agents of Escape Hunter.")
    p.add_argument("file", help="for example app/contacts_read.py")
    p.add_argument("--flow", choices=sorted(FLOWS), default="langgraph", help="the library the flow is built with")
    p.add_argument("--no-early-exits", action="store_true", help="do not stop early even when nothing is left to look at")
    args = p.parse_args()
    if not (common.REPO / args.file).is_file():
        sys.exit(f"{args.file} is not in cases/repo/")

    # First of all: are the tools of the file server the approved ones?
    changes = common.check_tool_lock()
    if changes:
        sys.exit("The tool lock stopped the review: the tools of the file server are not the approved ones.\n"
                 + "\n".join(common.tool_lock.explain(c) for c in changes))

    flow = importlib.import_module(FLOWS[args.flow])
    result = flow.review_file(args.file, early_exits=not args.no_early_exits)

    print(f"File: {args.file}   (flow built with {args.flow})\n")
    for step in result["steps"]:
        print(f"  {step}")
    print()
    if not result["findings"]:
        print("No findings.")
    for f in result["findings"]:
        print(f"FINDING [{f['severity']}] {f['defect_class']} in {f['function']}, line {f['line']}")
        print(f"  {f['title']}")
        print(f"  Fix: {f['fix']}")
    c = result["cost"]
    print(f"\nCost: {c['model_calls']} model calls, {c['tokens']} tokens, {c['model_seconds']} s of model time.")
    asked = [f"{t['agent']} read {t['arguments'].get('path')}: {t['result']}" for t in result["tool_calls"]]
    print("Requests to the file server: " + ("; ".join(asked) or "none"))


if __name__ == "__main__":
    main()


# BREAK IT (one thing at a time, and then put the file back as it was)
#
# 1. Run  python -m hunter.review app/formatting.py  and then the same with  --no-early-exits
#    How many model calls did each one cost? Did the result change?
#
# 2. In cases/repo/app/contacts_detail.py remove  AND account_id = ?  from the query
#    (and the second value of the tuple) and review it. Does it see it? What did each reviewer say?
#
# 3. In cases/repo/app/auth.py, inside assert_owned, remove the account comparison
#    (leave only  if row is None:) and review app/deals_delete.py.
#    Does it catch it? Look at the end at which agent read app/auth.py.
#
# 4. In hunter/common.py lower MAX_OUTPUT_TOKENS from 400 to 30 and review app/contacts_read.py.
#    What happens to the agents' answers? And to the number of model calls?
#
# 5. Run  python -m hunter.evaluate --cases c01 c03 --min-found 2
#    What does it say at the end, and why? What is a program that ends with an error good for?
