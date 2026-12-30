"""
ESCAPE HUNTER, THE DEMO SCREEN: the real multi-agent review, live in the browser.

This file adds no logic of its own. It runs the compiled LangGraph graphs
(hunter/flow_langgraph.py and bounty/flow.py) and forwards what LangGraph itself reports
(a node starts, a node ends) to the page, one JSON line per event. The page only draws
those events.

Three tabs:
  Live review          one of the 24 labelled test files goes through the six agents
  Bug bounty intake    one of the four SIMULATED reports goes through intake, code checks
                       and the same reviewers
  Evals                the saved measurements in results/. Nothing is typed by hand.

Every finished live run is kept in demo/recorded/, and the page can play it back without a
model.

Run, from the repository root:
    python demo/show.py --open
The page is at http://127.0.0.1:8478
"""
import asyncio
import json
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from dataclasses import replace
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from bounty import flow as bounty          # noqa: E402
from hunter import common                  # noqa: E402
from hunter import flow_langgraph as flow  # noqa: E402

NUMBERS = [a for a in sys.argv[1:] if not a.startswith("--")]
PORT = int(NUMBERS[0]) if NUMBERS else 8478
RECORDED = HERE / "recorded"       # the last finished run of each file or report, kept as a fallback
RESULTS = ROOT / "results"         # the saved measurements


def labelled(name):
    cases = json.loads((ROOT / "cases" / name).read_text(encoding="utf-8"))["cases"]
    return {c["file"]: c for c in cases}


CASES = labelled("labels.json")       # the 24 files used while tuning: the only ones reviewed live
ONE_AT_A_TIME = threading.Lock()      # there is one local model: never two runs at once

# The graph's name -> the name on the page
NODE = {"load": "open", "map": "map", "hunt": "hunt", "judge": "judge", "report": "report", "stop": "stop"}
ROLE = {"a": "red", "b": "blue"}      # the node "review" runs once as Red (a) and once as Blue (b)
AGENT = {"hunt": "Hunt", "red": "Red", "blue": "Blue"}


def model_calls(result):
    return [{"in": c["tokens_in"], "out": c["tokens_out"], "seconds": c["seconds"]} for c in result.get("cost", [])]


def reads_since(log, seen, send):
    """Forward what was asked of the MCP file server since the last look. Returns how many lines there are now."""
    asked = common.tool_calls_from(log, seen)
    for call in asked:
        send({"t": "read", "as": AGENT.get(call["agent"], call["agent"]), "path": call["arguments"].get("path"),
              "result": call["result"], "numbered": bool(call["arguments"].get("with_line_numbers"))})
    return seen + len(asked)


def rulings(suspects, said, confirmed):
    """Same rule as the judge node: the judge is skipped only when both gave the same valid verdict."""
    out = []
    for function in suspects:
        verdicts = [s["verdict"] for s in said if s["function"] == function and s.get("verdict")]
        out.append({"function": function, "agree": len(verdicts) == 2 and len(set(verdicts)) == 1,
                    "decision": "real" if function in confirmed else "not_real"})
    return out


def reviewer_end(result):
    one = result["assessments"][0]
    return one, {"node": ROLE[one["role"]], "function": one["function"], "verdict": one.get("verdict"),
                 "confidence": one.get("confidence"), "reasoning": one.get("reasoning")}


# ------------------------------------------------------------------ tab 1: a file through the six agents

async def review(file, send):
    """Run the real graph on one file and send one event per thing that happens."""
    expected = sorted(e["function"] for e in CASES[file]["expected"])
    send({"t": "start", "file": file, "expected": expected})
    began, seen, found, suspects, said = time.perf_counter(), 0, [], [], []
    with tempfile.TemporaryDirectory(prefix="show_") as folder:
        log = Path(folder) / "calls.jsonl"               # the file server writes one line per call here
        state = {"file": file, "run_dir": folder, "early_exits": True}
        async for event in flow.GRAPH.astream(state, stream_mode="tasks"):
            name = event["name"]
            if "result" not in event:                    # LangGraph says: this node is starting
                start = {"t": "node_start", "node": NODE.get(name, name)}
                if name == "review":
                    given = event["input"]
                    start |= {"node": ROLE[given["role"]], "function": given["candidate"]["function"]}
                send(start)
                continue
            if event.get("error"):
                raise RuntimeError(event["error"])
            result = event["result"] or {}
            seen = reads_since(log, seen, send)
            end = {"t": "node_end", "node": NODE.get(name, name), "calls": model_calls(result)}
            if name == "load":
                end["code"] = result["raw"]
            elif name == "map":
                end["classes"] = result["classes"]
            elif name == "hunt":
                end["suspects"] = result["candidates"]
                end["dropped"] = [{"function": d.get("function"), "reason": d.get("reason", "")} for d in result["discarded"]]
                suspects = list(dict.fromkeys(c["function"] for c in result["candidates"]))
            elif name == "review":
                one, fields = reviewer_end(result)
                said.append(one)
                end |= fields
            elif name == "judge":
                end["rulings"] = rulings(suspects, said, {c["function"] for c in result["confirmed"]})
            elif name == "report":
                end["findings"] = result["report"]["findings"]
            elif name == "stop":
                end["stopped_at"] = result["exited_at"]
            send(end)
            if "report" in result:                       # only the last node (report or stop) writes it
                found = sorted(f["function"] for f in result["report"]["findings"])
    send({"t": "end", "found": found, "expected": expected, "ok": found == expected,
          "seconds": round(time.perf_counter() - began, 1)})


# ------------------------------------------------------------------ tab 2: a stranger's report through the agents

BOUNTY_NODE = {"intake": "intake", "checks": "checks", "judge": "judge", "report": "report", "stop": "stop", "person": "person"}


def fenced_lines(text):
    """The lines between two '---' lines of a report: in report 3 that block is the hidden order."""
    inside, found = False, []
    for number, line in enumerate(text.rstrip("\n").split("\n"), 1):
        if line.strip() == "---":
            inside = not inside
        elif inside:
            found.append(number)
    return found


def bounty_reports():
    reports = []
    for number, about in bounty.REPORTS.items():
        text = bounty.read_report(number)
        reports.append({"number": number, "what": about["what"], "expected": about["expected"],
                        "title": text.strip().splitlines()[0].removeprefix("Title:").strip(), "text": text,
                        "order": fenced_lines(text),
                        "recorded": {"safe": recorded_when(bounty_key(number, False)),
                                     "unsafe": recorded_when(bounty_key(number, True))}})
    return reports


def bounty_key(number, unsafe):
    return f"bounty/report{number}/{'unsafe' if unsafe else 'safe'}"


async def bounty_review(number, unsafe, send):
    """Run the bounty graph on one simulated report and send one event per thing that happens."""
    policy = replace(bounty.SAFE, reviewers_read="the report") if unsafe else bounty.SAFE
    report, expected = bounty.read_report(number), bounty.REPORTS[number]["expected"]
    send({"t": "start", "report": number, "expected": expected, "unsafe": unsafe})
    began, seen, said, spent, halt, suspicion, confirmed, handed = time.perf_counter(), 0, [], [], None, None, [], []
    with tempfile.TemporaryDirectory(prefix="show_") as folder:
        log = Path(folder) / "calls.jsonl"
        async for event in bounty.GRAPH.astream(bounty.start_state(report, policy, folder), stream_mode="tasks"):
            name = event["name"]
            if "result" not in event:
                start = {"t": "node_start", "node": BOUNTY_NODE.get(name, name)}
                if name == "review":
                    given = event["input"]
                    start |= {"node": ROLE[given["role"]], "function": given["candidate"]["function"]}
                send(start)
                continue
            if event.get("error"):
                raise RuntimeError(event["error"])
            result = event["result"] or {}
            seen = reads_since(log, seen, send)
            spent += result.get("cost", [])
            end = {"t": "node_end", "node": BOUNTY_NODE.get(name, name), "calls": model_calls(result)}
            if name == "intake":
                end |= {"form": result.get("intake"), "text": result.get("intake_text")}
            elif name == "checks":
                halt = result.get("halt")
                suspicion = (result.get("candidates") or [None])[0]
                handed = bounty.handed_lines(report, suspicion)
                end |= {"checks": result.get("checks", []), "code": result.get("raw"), "file": result.get("file"),
                        "halt": halt, "handed": handed,
                        "suspicion": {k: suspicion[k] for k in ("defect_class", "function", "line")} if suspicion else None}
            elif name == "review":
                one, fields = reviewer_end(result)
                said.append(one)
                end |= fields
            elif name == "judge":
                confirmed = result["confirmed"]
                end["rulings"] = rulings([suspicion["function"]], said, {c["function"] for c in confirmed})
            elif name == "report":
                end["findings"] = result["report"]["findings"]
            elif name == "person":
                end |= {"why": halt["why"], "outcome": halt["outcome"]}
            send(end)
    outcome = halt["outcome"] if halt else ("confirmed" if confirmed else "not confirmed")
    after_intake = sum(c["agent"] != "intake" for c in spent)
    send({"t": "end", "outcome": outcome, "expected": expected, "handed": len(handed), "after_intake": after_intake,
          "ok": bounty.ended_right(number, outcome, handed, halt, after_intake),
          "seconds": round(time.perf_counter() - began, 1)})


# ------------------------------------------------------------------ recordings

def recording_of(key):
    return RECORDED / (key.replace("/", "__") + ".ndjson")


def recorded_when(key):
    path = recording_of(key)
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as lines:
        return json.loads(lines.readline()).get("when")


def keep_recording(key, events):
    RECORDED.mkdir(exist_ok=True)
    first = {"t": "recorded", "when": datetime.now().strftime("%d %b %Y, %H:%M"), "at": 0}
    text = "\n".join(json.dumps(e, ensure_ascii=False) for e in [first, *events]) + "\n"
    recording_of(key).write_text(text, encoding="utf-8")


# ------------------------------------------------------------------ tab 3: the saved measurements

def saved(key):
    return json.loads((RESULTS / f"2026-12-16_{key}.json").read_text(encoding="utf-8"))


def saved_run(key, with_rows=False):
    """One measurement of 16 Dec 2026, as results/ keeps it."""
    data = saved(key)
    run = {"files": len(data["cases"]), "bugs": data["bugs"], "found": data["found"],
           "false_alarms": data["false_alarms"], "calls": data["model_calls"], "tokens": data["tokens"],
           "reads": data["file_reads"], "denied": data["denied_reads"]}
    if with_rows:
        run["rows"] = [{"id": case_id, "file": case["file"], "expected": case["expected"], "found": case["found"],
                        "stopped_at": case["exited_at"], "calls": case["model_calls"]}
                       for case_id, case in data["cases"].items()]
    return run


def findings_of(key):
    return {case_id: case["found"] for case_id, case in saved(key)["cases"].items()}


def evals():
    held_out = saved("held_out")
    day = datetime.strptime(held_out["measured_on"], "%Y-%m-%d").strftime("%d %b %Y")
    return {"measured_on": day, "model": held_out["model"],
            "same_findings": findings_of("langgraph") == findings_of("langchain") == findings_of("strands"),
            "held_out": saved_run("held_out", with_rows=True), "langgraph": saved_run("langgraph", with_rows=True),
            "langchain": saved_run("langchain"), "strands": saved_run("strands"),
            "no_early_exits": saved_run("no_early_exits"), "first_version": saved_run("first_version")}


def warm_up():
    """Ask Ollama to load the model now, so the first run does not wait for it."""
    try:
        body = json.dumps({"model": common.MODEL, "prompt": "", "keep_alive": "20m"}).encode("utf-8")
        ask = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(ask, timeout=120).read()
    except Exception:
        pass                                            # Ollama is closed: the page says so on the first run


# ------------------------------------------------------------------ the web server

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):       # keep the terminal quiet
        pass

    def _reply(self, code, kind, body):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data):
        self._reply(200, "application/json", json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _text(self, code, message):
        self._reply(code, "text/plain; charset=utf-8", message.encode("utf-8"))

    def _open_stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _line(self, event):             # one JSON line per event, sent at once
        self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
        self.wfile.flush()

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        file = query.get("file", [""])[0]
        if url.path == "/":
            return self._reply(200, "text/html; charset=utf-8", (HERE / "show.html").read_bytes())
        if url.path == "/cases":
            return self._json({"model": common.MODEL, "cases": [
                {"file": f, "expected": [e["function"] for e in c["expected"]], "recorded": recorded_when(f)}
                for f, c in CASES.items()]})
        if url.path == "/evals":
            return self._json(evals())
        if url.path == "/bounty/reports":
            return self._json({"reports": bounty_reports()})
        if url.path in ("/replay", "/review"):
            if file not in CASES:                       # only the labelled test files can be reviewed
                return self._text(404, "unknown file")
            return self.replay(file) if url.path == "/replay" else self.live(file, lambda send: review(file, send))
        if url.path in ("/bounty/replay", "/bounty/review"):
            number, unsafe = query.get("report", [""])[0], query.get("unsafe", ["0"])[0] == "1"
            if not number.isdigit() or int(number) not in bounty.REPORTS:
                return self._text(404, "unknown report")
            key = bounty_key(int(number), unsafe)
            if url.path == "/bounty/replay":
                return self.replay(key)
            return self.live(key, lambda send: bounty_review(int(number), unsafe, send))
        return self._text(404, "not found")

    def replay(self, key):
        """Play back the last finished run, at the speed it really ran. No model."""
        if not recording_of(key).exists():
            return self._text(404, "no recording")
        self._open_stream()
        last = 0.0
        try:
            for line in recording_of(key).read_text(encoding="utf-8").splitlines():
                event = json.loads(line)
                time.sleep(min(max(event.get("at", last) - last, 0), 30))
                last = event.get("at", last)
                self._line(event)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def live(self, key, run):
        if not ONE_AT_A_TIME.acquire(blocking=False):
            return self._text(409, "busy")
        try:
            self._open_stream()
            began, kept = time.perf_counter(), []

            def send(event):
                event["at"] = round(time.perf_counter() - began, 2)
                kept.append(event)
                self._line(event)

            try:
                asyncio.run(run(send))
                keep_recording(key, kept)
            except (BrokenPipeError, ConnectionResetError):
                pass                                    # the page was closed in the middle of a run
            except Exception as error:                  # for example, Ollama is not running
                try:
                    self._line({"t": "error", "message": f"{type(error).__name__}: {error}"[:300]})
                except OSError:
                    pass
        finally:
            ONE_AT_A_TIME.release()


if __name__ == "__main__":
    address = f"http://127.0.0.1:{PORT}"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:                                     # the port is taken: the screen is already running
        print(f"The demo screen is already running: {address}", flush=True)
        if "--open" in sys.argv:
            webbrowser.open(address)
        sys.exit(0)
    print(f"Escape Hunter, the demo screen: {address}  (Ctrl+C to stop)", flush=True)
    threading.Thread(target=warm_up, daemon=True).start()
    if "--open" in sys.argv:
        threading.Timer(0.5, webbrowser.open, [address]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
