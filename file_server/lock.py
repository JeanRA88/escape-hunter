"""
TOOL LOCK: warns when the description of a tool changed after it was approved.

The model decides what to do by reading the description of each tool. Whoever changes
that text is giving the model orders. So, before the agents may use a server:

  1. A person reads the tools and approves them. A fingerprint of each one is kept
     (a hash: a short number computed from the text; change one letter and it differs).
  2. Every time a review starts, the fingerprint of what the server offers NOW is
     compared with the one that was kept.

If they do not match, the review does not start.

Use:
    python -m file_server.lock approve     keep today's fingerprints
    python -m file_server.lock check       compare with the kept ones
"""
import argparse
import difflib
import hashlib
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

from file_server.client import Server, server_command

HERE = Path(__file__).resolve().parent
APPROVED = HERE / "approved_tools.json"


def fingerprint(tool):
    """The fingerprint of EVERYTHING the server says about one tool.

    Not only the description: also the contract of each argument, which has its own
    sentences and the model reads them just the same. Keys are sorted so that the same
    content always gives the same fingerprint.
    """
    text = json.dumps(tool, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def current_tools():
    """What the server offers right now. Started for an agent that may read nothing."""
    with tempfile.TemporaryDirectory() as folder:
        with Server(server_command("tool_lock", log=Path(folder) / "calls.jsonl")) as server:
            return server.tools()


def approve(tools, file=APPROVED):
    """Keep today's tools as the good ones."""
    kept = {
        "approved_on": date.today().isoformat(),
        "tools": {t["name"]: {"sha256": fingerprint(t), "definition": t} for t in tools},
    }
    file.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def differences(tools, file=APPROVED):
    """Compares what the server offers now with what was approved. Empty list = all the same."""
    approved = json.loads(file.read_text(encoding="utf-8"))["tools"]
    now = {t["name"]: t for t in tools}
    found = []
    for name, tool in now.items():
        if name not in approved:
            found.append({"tool": name, "what": "is new: nobody approved it", "before": None, "now": tool})
        elif fingerprint(tool) != approved[name]["sha256"]:
            found.append({"tool": name, "what": "changed since it was approved",
                          "before": approved[name]["definition"], "now": tool})
    for name in approved:
        if name not in now:
            found.append({"tool": name, "what": "is gone", "before": approved[name]["definition"], "now": None})
    return found


def explain(difference):
    """Shows what changed, for a person to read. Lines with + are the added ones."""
    lines = [f"  {difference['tool']}: {difference['what']}"]
    before, now = difference["before"], difference["now"]
    if before and now:
        for key in sorted(set(before) | set(now)):
            if before.get(key) == now.get(key):
                continue
            lines.append(f"      in '{key}':")
            change = difflib.unified_diff(_as_lines(before.get(key)), _as_lines(now.get(key)),
                                          "approved", "now", lineterm="", n=0)
            lines += [f"      {line}" for line in change]
    return "\n".join(lines)


def _as_lines(value):
    """One piece of the definition, split into lines so that it can be compared."""
    if isinstance(value, str):
        return value.splitlines()
    return json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False).splitlines()


def main():
    p = argparse.ArgumentParser(description="Approve the tools of the file server, or check that they did not change.")
    p.add_argument("command", choices=("approve", "check"))
    args = p.parse_args()
    tools = current_tools()

    if args.command == "approve":
        # To approve is to read. So the text of each tool is shown before it is kept.
        for t in tools:
            print(f"{t['name']}\n    {t['description']}\n    fingerprint: {fingerprint(t)[:16]}...\n")
        approve(tools)
        print(f"Kept {len(tools)} fingerprints in {APPROVED.name}.")
        return

    if not APPROVED.exists():
        sys.exit("Nothing is approved yet. Run first: python -m file_server.lock approve")
    found = differences(tools)
    if not found:
        print(f"The {len(tools)} tools are the approved ones. The server can be used.")
        return
    print("IT DOES NOT MATCH WHAT WAS APPROVED. The agents must not use this server:\n")
    for d in found:
        print(explain(d) + "\n")
    sys.exit(1)


if __name__ == "__main__":
    main()
