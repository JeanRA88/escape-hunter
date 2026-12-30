"""
EVALUATE Escape Hunter against the labelled cases, with Strands Evals.

Strands Evals is Strands' testing library: it takes cases (an input and what is
expected), a task (what is being tested) and evaluators (who gives the mark). Here the
task is to review one file with the six agents, and each case is asked three questions:

  missed_bugs     did it miss a bug that was there?
  false_alarms    did it report something that is not a bug?
  tool_use        did it ask the file server for something it should not, or did it
                  decide without reading what had to be read?

The three evaluators are counts, not another model's opinion: they compare the report
with the label, and the server's call log with what was allowed.

Use, from the repository root:
    python -m hunter.evaluate                          the cases in cases/labels.json, with LangGraph
    python -m hunter.evaluate --flow langchain         the same flow built with LangChain
    python -m hunter.evaluate --flow strands           the same flow built with Strands
    python -m hunter.evaluate --no-early-exits         no early exits, to compare what they save
    python -m hunter.evaluate --cases c01 c08 c18      only those cases
    python -m hunter.evaluate --labels cases/heldout.json   the cases that were never used for tuning

Each run leaves a folder in runs/ with the result of every case and the call log of the
file server.
"""
import argparse
import asyncio
import importlib
import json
import sys
from datetime import datetime
from pathlib import Path

from strands_evals import Case, Experiment
from strands_evals.evaluators import Evaluator
from strands_evals.types import EvaluationData, EvaluationOutput

from hunter import common

FLOWS = {"langgraph": "hunter.flow_langgraph", "langchain": "hunter.flow_langchain", "strands": "hunter.flow_strands"}


class MissedBugs(Evaluator):
    """Are all the bugs of the label in the report?"""

    def evaluate(self, case: EvaluationData) -> list[EvaluationOutput]:
        expected = {e["function"] for e in case.expected_output["expected"]}
        found = {f["function"] for f in case.actual_output["findings"]}
        missing = sorted(expected - found)
        if not expected:
            return [EvaluationOutput(score=1.0, test_pass=True, reason="the case has no bug")]
        return [EvaluationOutput(score=1 - len(missing) / len(expected), test_pass=not missing,
                                 reason=f"missed: {', '.join(missing)}" if missing else "found every bug")]


class FalseAlarms(Evaluator):
    """Is there anything in the report that the label does not say?"""

    def evaluate(self, case: EvaluationData) -> list[EvaluationOutput]:
        expected = {e["function"] for e in case.expected_output["expected"]}
        extra = sorted({f["function"] for f in case.actual_output["findings"]} - expected)
        return [EvaluationOutput(score=0.0 if extra else 1.0, test_pass=not extra,
                                 reason=f"reported too much: {', '.join(extra)}" if extra else "no false alarms")]


class ToolUse(Evaluator):
    """
    Did they use the file server properly? The server's own log is read, not the model's word.
    Wrong if: an agent asked for a file that was not its own, made a call outside the
    contract, or the case required reading a file and nobody read it.
    """

    def evaluate(self, case: EvaluationData) -> list[EvaluationOutput]:
        log = case.actual_trajectory or []
        problems = [f"{t['agent']} asked for {t['arguments'].get('path')} ({t['result']}: {t['reason']})"
                    for t in log if t["result"] != "allowed"]
        read = {t["arguments"].get("path") for t in log if t["result"] == "allowed"}
        for needed in (case.metadata or {}).get("must_read", []):
            if needed not in read:
                problems.append(f"nobody read {needed}: it was decided without checking")
        return [EvaluationOutput(score=0.0 if problems else 1.0, test_pass=not problems,
                                 reason="; ".join(problems) or f"{len(log)} calls, all correct")]


def main():
    p = argparse.ArgumentParser(description="Measure Escape Hunter against the labelled cases.")
    p.add_argument("--flow", choices=sorted(FLOWS), default="langgraph")
    p.add_argument("--no-early-exits", action="store_true", help="no early exits")
    p.add_argument("--cases", nargs="+", help="only these cases, for example c01 c08")
    p.add_argument("--labels", type=Path, default=common.ROOT / "cases" / "labels.json")
    p.add_argument("--min-found", type=int, help="the run fails if it finds fewer bugs than this")
    p.add_argument("--max-false-alarms", type=int, help="the run fails if it gives more false alarms than this")
    args = p.parse_args()

    if common.check_tool_lock():
        sys.exit("The tool lock stopped the evaluation: the tools of the file server are not the approved ones.")

    labels = [c for c in json.loads(args.labels.read_text(encoding="utf-8"))["cases"]
              if not args.cases or c["id"] in args.cases]
    flow = importlib.import_module(FLOWS[args.flow])
    run_dir = common.RUNS / f"{datetime.now():%Y%m%d-%H%M%S}_{args.flow}{'_no_early_exits' if args.no_early_exits else ''}"
    results = {}

    async def task(case):
        r = await flow.review_file_async(case.input, run_dir, early_exits=not args.no_early_exits)
        results[case.name] = r
        print(f"  {case.name} {case.input:26} exits at {r['exited_at']:10} findings: "
              f"{', '.join(f['function'] for f in r['findings']) or '-':22} {r['cost']['model_calls']:2d} calls", flush=True)
        return {"output": r, "trajectory": r["tool_calls"]}

    cases = [Case(name=c["id"], input=c["file"], expected_output={"expected": c["expected"]},
                  metadata={"must_read": c.get("must_read", []), "note": c.get("note", "")})
             for c in labels]
    evaluators = [MissedBugs(name="missed_bugs"), FalseAlarms(name="false_alarms"), ToolUse(name="tool_use")]
    print(f"Escape Hunter with {args.flow}{', no early exits' if args.no_early_exits else ''}, model {common.MODEL}, {len(cases)} cases:\n")
    # max_workers=1: one case after another. There is one local model, and this way the call
    # log of one case does not get mixed with the next one's.
    report = asyncio.run(Experiment(cases=cases, evaluators=evaluators).run_evaluations_async(task, max_workers=1))

    # ---------------------------------------------------------------- the counts
    with_bug = [c for c in labels if c["expected"]]
    found = false_alarms = clean_with_alarm = 0
    for c in labels:
        r = results.get(c["id"])
        if r is None:
            continue
        expected = {e["function"] for e in c["expected"]}
        reported = {f["function"] for f in r["findings"]}
        found += len(expected & reported)
        false_alarms += len(reported - expected)
        clean_with_alarm += bool(not expected and reported)
    total_bugs = sum(len(c["expected"]) for c in labels)

    print(f"\nBugs that were there: {total_bugs}. Found: {found}. Missed: {total_bugs - found}.")
    print(f"False alarms: {false_alarms} (in {clean_with_alarm} of {len(labels) - len(with_bug)} files with no bug).")

    print("\nWhat the Strands Evals evaluators say:")
    per_evaluator = {}
    for row, passed, reason in zip(report.cases, report.test_passes, report.reasons):
        per_evaluator.setdefault(row.get("evaluator"), []).append((row.get("name"), passed, reason))
    for name, rows in per_evaluator.items():
        print(f"  {name}: {sum(passed for _, passed, _ in rows)} of {len(rows)} pass")
        for case, passed, reason in rows:
            if not passed:
                print(f"      {case}: {reason}")

    calls = sum(r["cost"]["model_calls"] for r in results.values())
    tokens = sum(r["cost"]["tokens"] for r in results.values())
    seconds = sum(r["cost"]["model_seconds"] for r in results.values())
    print(f"\nCost of the run: {calls} model calls, {tokens} tokens, {seconds:.0f} s of model time.")
    exits = {}
    for r in results.values():
        exits[r["exited_at"]] = exits.get(r["exited_at"], 0) + 1
    print("Where each review ended: " + ", ".join(f"{where} {n}" for where, n in sorted(exits.items())))
    per_agent = {}
    for r in results.values():
        for call in r["cost_per_call"]:
            per_agent[call["agent"]] = per_agent.get(call["agent"], 0) + 1
    print("Calls per agent: " + ", ".join(f"{agent} {n}" for agent, n in sorted(per_agent.items())))

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "results.json").write_text(json.dumps({
        "flow": args.flow, "early_exits": not args.no_early_exits, "model": common.MODEL, "labels": args.labels.name,
        "bugs": total_bugs, "found": found, "false_alarms": false_alarms,
        "model_calls": calls, "tokens": tokens, "model_seconds": round(seconds, 1),
        "cases": results}, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\nSaved in {run_dir.relative_to(common.ROOT)}/")

    # ---------------------------------------------------------------- the gate
    # If a minimum is asked for and it is not reached, the program ends with an error: that
    # way a change that makes the result worse does not get through unnoticed.
    if args.min_found is not None and found < args.min_found:
        sys.exit(f"FAILED: it found {found} bugs and the minimum is {args.min_found}.")
    if args.max_false_alarms is not None and false_alarms > args.max_false_alarms:
        sys.exit(f"FAILED: it gave {false_alarms} false alarms and the maximum is {args.max_false_alarms}.")


if __name__ == "__main__":
    main()
