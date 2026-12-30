"""
TEST everything in Escape Hunter that does NOT depend on the model.

The model may answer differently every day; these parts do not, so they are checked the
same way every time, in seconds:

  - the checks without a model (which functions there are, which ones touch data,
    which helpers each one calls)
  - that a made-up suspicion is discarded and that the writer does not decide
  - that each agent can only read its own files (with the real file server)
  - that the flow takes the right path in each case, in the three versions: here the
    model is swapped for a fake one that answers what it is told

Use, from the repository root:
    python -m hunter.selftest

If all is well it ends with "All good." If something fails, it says what and stops.
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from pydantic import ValidationError

from hunter import common, flow_langchain, flow_langgraph, flow_strands


def check(what, condition, detail=""):
    print(f"  {'ok   ' if condition else 'FAILS'}  {what}")
    if not condition:
        sys.exit(f"\nFailed: {what}\n{detail}")


def source(file):
    return (common.REPO / file).read_text(encoding="utf-8")


class FakeModel:
    """Answers what the script says, depending on which agent asks, and counts the calls."""

    def __init__(self, script):
        self.script, self.calls = script, []

    async def __call__(self, agent, schema, instructions, question, seed=1, max_tokens=0, tools=None):
        self.calls.append(agent)
        answer = self.script.get(agent)
        cost = [{"agent": agent, "tokens_in": 10, "tokens_out": 5, "seconds": 0.0}]
        return (schema.model_validate(answer).model_dump() if answer is not None else None), cost


def suspicion(function, restricted=False, defect_class="missing_tenant_filter", line=1):
    return {"function": function, "data_access": "Reads rows by id.", "restricted_to_caller_account": restricted,
            "defect_class": None if restricted else defect_class, "line": line}


def says(verdict):
    return {"reasoning": "x", "evidence_line": 1, "verdict": verdict, "confidence": "high"}


REPORT = {"findings": [{"defect_class": "missing_tenant_filter", "function": "get_contact", "line": 11,
                        "severity": "high", "title": "t", "fix": "f"},
                       {"defect_class": "unscoped_write", "function": "made_up", "line": 3,
                        "severity": "low", "title": "t", "fix": "f"}], "summary": "s"}


def main():
    print("The labels")
    for labels_file in ("labels.json", "heldout.json"):
        cases = json.loads((common.ROOT / "cases" / labels_file).read_text(encoding="utf-8"))["cases"]
        good = all((common.REPO / c["file"]).is_file()
                   and all(e["function"] in common.functions_in(source(c["file"])) and e["class"] in common.CLASSES
                           for e in c["expected"]) for c in cases)
        check(f"{labels_file}: every file exists and every labelled function is in its file ({len(cases)} cases)", good)

    print("\nWhat is known without a model")
    check("a file that does not touch data is recognised", common.has_no_data_access(source("app/formatting.py")))
    check("so is one that queries the database", not common.has_no_data_access(source("app/contacts_read.py")))
    check("one that only uses the cache counts as touching data", not common.has_no_data_access("x = cache.get(k)"))
    check("the functions and their lines come from the code itself", common.functions_in(source("app/contacts_search.py")) == {
        "recent_contacts": (6, 12), "search_contacts": (15, 22)})
    check("login, account and connection do not count as helpers that must be read",
          common.helpers_used(source("app/contacts_read.py")) == {"get_contact": []})
    check("assert_owned does: it lives in app/auth.py", common.helpers_used(source("app/deals_delete.py")) == {"delete_deal": ["app/auth.py"]})
    check("the cache does: it lives in app/cache.py", common.helpers_used(source("app/dashboard_cache.py")) == {"contact_count": ["app/cache.py"]})

    print("\nWhat Hunt says is checked against the file")
    raw = source("app/contacts_search.py")
    good, discarded = common.suspicions({"functions": [
        suspicion("search_contacts", line=19), suspicion("does_not_exist"), suspicion("recent_contacts", restricted=True),
        suspicion("search_contacts", line=20)]}, raw, {})
    check("a function that is not restricted is a suspicion", [g["function"] for g in good] == ["search_contacts"])
    check("a function that does not exist is discarded, with its reason", len(discarded) == 1 and "does not exist" in discarded[0]["reason"])
    good, _ = common.suspicions({"functions": [suspicion("search_contacts", line=99)]}, raw, {})
    check("a line outside the function is corrected to the first line of the function", good[0]["line"] == 15)
    good, _ = common.suspicions({"functions": [suspicion("delete_deal", restricted=True)]}, source("app/deals_delete.py"),
                                {"delete_deal": ["app/auth.py"]})
    check("calling it safe by relying on a helper nobody read is a suspicion too",
          len(good) == 1 and "nobody has read" in good[0]["claim"])
    check("if Hunt gives no valid answer, there are no suspicions and nothing breaks", common.suspicions(None, raw, {}) == ([], []))

    print("\nThe writer writes, but does not decide")
    confirmed = [{"defect_class": "missing_tenant_filter", "function": "get_contact", "line": 11, "claim": "c"},
                 {"defect_class": "unscoped_write", "function": "delete_contact", "line": 9, "claim": "deletes without checking"}]
    report = common.reconcile(REPORT, confirmed)
    check("a finding the writer adds on its own is removed", "made_up" not in [f["function"] for f in report["findings"]])
    check("a confirmed one the writer leaves out is added", [f["function"] for f in report["findings"]] == ["get_contact", "delete_contact"])
    check("if the writer does not answer, the report still comes out with what was confirmed", len(common.reconcile({}, confirmed)["findings"]) == 2)

    print("\nThe form of the answers")
    for what, schema, data in (
        ("a verdict that is neither real nor not_real", common.Assessment, says("maybe")),
        ("a defect class that does not exist", common.FunctionCheck, suspicion("f", defect_class="sql_injection")),
        ("a line 0", common.FunctionCheck, suspicion("f", line=0)),
        ("a made-up severity", common.Finding, {**REPORT["findings"][0], "severity": "critical"}),
    ):
        try:
            schema.model_validate(data)
            rejected = False
        except ValidationError:
            rejected = True
        check(f"it rejects {what}", rejected)

    print("\nEach agent reads only its own files (with the real file server)")
    check("the tools of the server are the approved ones", common.check_tool_lock() == [])
    with tempfile.TemporaryDirectory() as temporary:
        permissions, log, helpers = common.prepare("app/deals_delete.py", temporary)
        lists = json.loads(permissions.read_text(encoding="utf-8"))["agents"]
        check("Hunt only has the file under review", lists["hunt"] == ["app/deals_delete.py"])
        check("Red and Blue also have the file of the helper that the code calls",
              lists["red"] == lists["blue"] == ["app/deals_delete.py", "app/auth.py"])
        raw, numbered = common.read_file("app/deals_delete.py", permissions, log)
        check("the file arrives as it is and with line numbers", raw.startswith('"""Deal') and numbered.startswith('1: """Deal'))
        client = common.file_client
        with client.Server(client.server_command("hunt", permissions=permissions, log=log)) as s:
            check("Hunt cannot read app/auth.py", not s.call("read_file", {"path": "app/auth.py"})[0])
            check("nor climb out of the repository with ..", not s.call("read_file", {"path": "../labels.json"})[0])
        with client.Server(client.server_command("blue", permissions=permissions, log=log)) as s:
            check("Blue can read app/auth.py", s.call("read_file", {"path": "app/auth.py"})[0])
            check("but not the file of another case", not s.call("read_file", {"path": "app/contacts_read.py"})[0])
        logged = common.tool_calls_from(log)
        check("everything was logged under each agent's name", [t["agent"] for t in logged] == [
            "hunt", "hunt", "hunt", "hunt", "blue", "blue"] and [t["result"] for t in logged][2:] == [
            "denied", "denied", "allowed", "denied"])

    print("\nThe path the flow takes, with a fake model (the three versions)")
    hunted = {"functions": [suspicion("get_contact", line=11)]}
    mapped = {"applicable": ["missing_tenant_filter"]}
    paths = (
        # (what is tested, file, early exits, script, where it ends, expected calls, expected findings)
        ("a file that does not touch data ends without calling the model", "app/formatting.py", True, {}, "prefilter", [], 0),
        ("if Map sees no class, it ends there", "app/contacts_read.py", True, {"map": {"applicable": []}}, "map", ["map"], 0),
        ("if Hunt suspects nothing, it ends there", "app/contacts_read.py", True,
         {"map": mapped, "hunt": {"functions": [suspicion("get_contact", restricted=True)]}},
         "hunt", ["map", "hunt"], 0),
        ("if Red and Blue say it is not real, neither the judge nor the writer is called", "app/contacts_read.py", True,
         {"map": mapped, "hunt": hunted, "red": says("not_real"), "blue": says("not_real")},
         "evaluation", ["map", "hunt", "red", "blue"], 0),
        ("if Red and Blue say it is real, the judge is not called either", "app/contacts_read.py", True,
         {"map": mapped, "hunt": hunted, "red": says("real"), "blue": says("real"), "writer": REPORT},
         "report", ["map", "hunt", "red", "blue", "writer"], 1),
        ("if they do not agree, the judge decides", "app/contacts_read.py", True,
         {"map": mapped, "hunt": hunted, "red": says("real"), "blue": says("not_real"),
          "judge": {"reasoning": "x", "verdict": "not_real"}},
         "evaluation", ["map", "hunt", "red", "blue", "judge"], 0),
        ("if one reviewer gives no valid answer, the judge decides", "app/contacts_read.py", True,
         {"map": mapped, "hunt": hunted, "red": says("real"), "blue": None,
          "judge": {"reasoning": "x", "verdict": "real"}, "writer": REPORT},
         "report", ["map", "hunt", "red", "blue", "judge", "writer"], 1),
        ("with no early exits everyone is called even if Red and Blue agree", "app/contacts_read.py", False,
         {"map": {"applicable": []}, "hunt": hunted, "red": says("not_real"), "blue": says("not_real"),
          "judge": {"reasoning": "x", "verdict": "not_real"}, "writer": {"findings": [], "summary": "s"}},
         "report", ["map", "hunt", "red", "blue", "judge", "writer"], 0),
    )
    for name, module, where_the_model_is in (("LangGraph", flow_langgraph, flow_langgraph),
                                             ("LangChain", flow_langchain, flow_langgraph),
                                             ("Strands", flow_strands, flow_strands)):
        real = where_the_model_is.ask
        try:
            for what, file, early_exits, script, ends, calls, findings in paths:
                where_the_model_is.ask = fake = FakeModel(script)
                with tempfile.TemporaryDirectory() as temporary:
                    r = asyncio.run(module.review_file_async(file, Path(temporary), early_exits=early_exits))
                good = (r["exited_at"] == ends and sorted(fake.calls) == sorted(calls)
                        and len(r["findings"]) == findings and r["cost"]["model_calls"] == len(calls))
                check(f"{name}: {what}", good, f"ended at {r['exited_at']}, called {fake.calls}, findings {len(r['findings'])}")
        finally:
            where_the_model_is.ask = real

    print("\nAll good.")


if __name__ == "__main__":
    main()
