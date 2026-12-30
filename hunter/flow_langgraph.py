"""
ESCAPE HUNTER IN LANGGRAPH: the six agents as a graph with shared state.

LangGraph lets the work be drawn as boxes (nodes) and arrows. Three things are
used here so that no model call is spent for nothing:

  shared state     the file is read ONCE and every agent works on that copy
  parallel         Red and Blue review each suspicion at the same time,
  reviews          without seeing each other
  early exits      when a step leaves nothing to look at, the graph ends there
                   and the remaining agents are not called

The arrows:

  load ─► map ─► hunt ─► Red and Blue (for each suspicion) ─► judge ─► report
    │       │       │                                            │
    └───────┴───────┴──────────────── stop ◄────────────────────┘
  (touches  (no     (no                                 (nothing confirmed)
   no data)  class)  suspicion)

With early_exits=False there are no early exits: that is how their saving is measured.

Use:
    python -m hunter.review app/contacts_read.py
"""
import asyncio
import operator
import time
from pathlib import Path
from typing import Annotated, TypedDict

from langchain.agents import create_agent
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from hunter import common


class State(TypedDict, total=False):
    """What all the nodes share. Each node returns only what changes."""
    file: str
    run_dir: str
    early_exits: bool
    permissions: str
    log: str
    helpers: dict              # per function, the other files where the functions it calls live
    raw: str                   # the file as it is
    numbered: str              # the file with line numbers: what the agents read
    classes: list[str]
    candidates: list[dict]
    discarded: list[dict]
    confirmed: list[dict]
    report: dict
    exited_at: str
    # These three are filled by several nodes at once: each one's part is added to the list.
    assessments: Annotated[list[dict], operator.add]
    cost: Annotated[list[dict], operator.add]
    steps: Annotated[list[str], operator.add]


def model(seed=1, temperature=0.0, max_tokens=common.MAX_OUTPUT_TOKENS):
    # temperature=0: vary as little as possible. reasoning=False: answer without thinking aloud.
    # num_predict: the most it may write. Without that limit, a loop in the model never ends.
    return ChatOllama(model=common.MODEL, temperature=temperature, reasoning=False, num_ctx=8192,
                      seed=seed, num_predict=max_tokens)


async def ask(agent, schema, instructions, question, seed=1, max_tokens=common.MAX_OUTPUT_TOKENS):
    """
    One model call whose answer must have the form `schema`.

    The answer does not count if it takes too long, if it is cut by the limit or if it does
    not fit the form. Then it is tried once more, with some temperature (with 0 it would
    repeat the same thing letter by letter). If that fails too, it returns None and the
    caller decides.
    """
    costs, answer = [], None
    for attempt in range(2):
        with_schema = model(seed + attempt, 0.0 if attempt == 0 else 0.4, max_tokens).with_structured_output(schema, include_raw=True)
        start = time.perf_counter()
        try:
            r = await asyncio.wait_for(with_schema.ainvoke([("system", instructions), ("human", question)]), common.TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            r = None
        usage = (r["raw"].usage_metadata if r else None) or {}
        costs.append({"agent": agent, "tokens_in": usage.get("input_tokens", 0),
                      "tokens_out": usage.get("output_tokens", 0),
                      "seconds": round(time.perf_counter() - start, 2)})
        cut = bool(r) and r["raw"].response_metadata.get("done_reason") == "length"
        if r and r["parsed"] is not None and not cut:
            answer = r["parsed"].model_dump()
            break
    return answer, costs


# ------------------------------------------------------------------ the nodes

async def load(state: State):
    permissions, log, helpers = common.prepare(state["file"], state["run_dir"])
    raw, numbered = await asyncio.to_thread(common.read_file, state["file"], permissions, log)
    return {"permissions": str(permissions), "log": str(log), "helpers": helpers,
            "raw": raw, "numbered": numbered,
            "steps": [f"load: {len(raw.splitlines())} lines read through the file server"]}


def after_load(state: State):
    if state["early_exits"] and common.has_no_data_access(state["raw"]):
        return "stop"
    return "map"


async def map_file(state: State):
    r, cost = await ask("map", common.Triage, *common.map_prompt(state["file"], state["numbered"]))
    classes = r["applicable"] if r else list(common.CLASSES)    # if Map fails, everything is checked
    return {"classes": classes, "cost": cost, "steps": [f"map: {', '.join(classes) or 'no class applies'}"]}


def after_map(state: State):
    return "stop" if state["early_exits"] and not state["classes"] else "hunt"


async def hunt(state: State):
    classes = state["classes"] or list(common.CLASSES)
    # Hunt writes one entry per function: it gets more room than the others.
    r, cost = await ask("hunt", common.Hunt, *common.hunt_prompt(
        state["file"], state["numbered"], classes, common.functions_in(state["raw"])), max_tokens=1500)
    # No model: does what it points at exist? And does it call something safe by relying on code it has not read?
    candidates, discarded = common.suspicions(r, state["raw"], state["helpers"])
    step = "hunt: " + (", ".join(f"{c['function']} ({c['defect_class']})" for c in candidates) or "no suspicion")
    if discarded:
        step += f" | discarded without a model: {len(discarded)}"
    return {"candidates": candidates, "discarded": discarded, "cost": cost, "steps": [step]}


def fan_out(state: State):
    """Each suspicion sends two orders out at the same time: one for Red (a) and one for Blue (b)."""
    if not state["candidates"]:
        return "stop"
    shared = {k: state[k] for k in ("file", "numbered", "permissions", "log")}
    return [Send("review", {**shared, "candidate": c, "role": role,
                            "can_read": state["helpers"].get(c["function"], [])})
            for c in state["candidates"] for role in ("a", "b")]


async def review(order: dict):
    """One reviewer looks at ONE suspicion. It does not know what the other one says."""
    role, candidate = order["role"], order["candidate"]
    agent = common.AGENT_OF_ROLE[role]
    instructions, question = common.reviewer_prompt(role, order["file"], order["numbered"], candidate, order["can_read"])
    seed = 1 if role == "a" else 2
    cost, answer = [], None

    if not order["can_read"]:
        # The function calls nothing from another file: there is nothing else to read, so no tool is needed.
        answer, cost = await ask(agent, common.Assessment, instructions, question, seed)
    else:
        # Its own file server, started under ITS name: that is where its list is.
        program, arguments = common.server_command(agent, order["permissions"], order["log"])
        client = MultiServerMCPClient({"files": {"transport": "stdio", "command": program, "args": arguments}})
        start = time.perf_counter()
        r = {"messages": []}
        async with client.session("files") as session:
            read = [t for t in await load_mcp_tools(session) if t.name == "read_file"]
            with_tool = create_agent(model(seed), tools=read, response_format=common.Assessment,
                                     system_prompt=instructions)
            try:
                # recursion_limit: at most 12 steps between the model and the tool.
                r = await asyncio.wait_for(with_tool.ainvoke(
                    {"messages": [{"role": "user", "content": question}]}, {"recursion_limit": 12}), 2 * common.TIMEOUT_SECONDS)
            except Exception as error:     # it ran out of time or of steps, or returned something unreadable
                r = {"messages": [], "failure": type(error).__name__}
        took = time.perf_counter() - start
        from_model = [m for m in r["messages"] if getattr(m, "usage_metadata", None)]
        cost = [{"agent": agent, "tokens_in": m.usage_metadata.get("input_tokens", 0),
                 "tokens_out": m.usage_metadata.get("output_tokens", 0),
                 "seconds": round(took / len(from_model), 2)} for m in from_model]
        if not cost:
            cost = [{"agent": agent, "tokens_in": 0, "tokens_out": 0, "seconds": round(took, 2)}]
        if r.get("structured_response") is not None:
            answer = r["structured_response"].model_dump()
        elif r["messages"]:
            # Measured: sometimes the model reads the file and answers with a paragraph instead of
            # the required form. It is asked to write up what it already reasoned: one more call.
            clean = model(seed).with_structured_output(common.Assessment, include_raw=True)
            start = time.perf_counter()
            try:
                tidy = await asyncio.wait_for(clean.ainvoke(
                    [("system", instructions), *r["messages"],
                     ("human", "Now give that assessment in the required form.")]), common.TIMEOUT_SECONDS)
            except Exception:
                tidy = None
            usage = (tidy["raw"].usage_metadata if tidy else None) or {}
            cost.append({"agent": agent, "tokens_in": usage.get("input_tokens", 0),
                         "tokens_out": usage.get("output_tokens", 0), "seconds": round(time.perf_counter() - start, 2)})
            if tidy and tidy["parsed"] is not None and tidy["raw"].response_metadata.get("done_reason") != "length":
                answer = tidy["parsed"].model_dump()

    assessment = {"role": role, "function": candidate["function"], **(answer or {"verdict": None})}
    said = f"{answer['verdict']} ({answer['confidence']})" if answer else "gave no valid answer"
    return {"assessments": [assessment], "cost": cost,
            "steps": [f"reviewer {role.upper()} on {candidate['function']}: {said}"]}


async def judge(state: State):
    confirmed, cost, steps = [], [], []
    for c in state["candidates"]:
        said = [a for a in state["assessments"] if a["function"] == c["function"] and a.get("verdict")]
        verdicts = {a["verdict"] for a in said}
        if state["early_exits"] and len(said) == 2 and len(verdicts) == 1:
            decision = verdicts.pop()            # both agree: the judge is not needed
            steps.append(f"judge {c['function']}: A and B agree ({decision}), the judge is not called")
        else:
            r, spent = await ask("judge", common.Ruling, *common.judge_prompt(state["file"], state["numbered"], c, said))
            cost += spent
            decision = r["verdict"] if r else "real"   # if the judge fails, it is left for a person to look at
            steps.append(f"judge {c['function']}: the judge decides {decision}")
        if decision == "real":
            confirmed.append(c)
    return {"confirmed": confirmed, "cost": cost, "steps": steps}


def after_judge(state: State):
    return "stop" if state["early_exits"] and not state["confirmed"] else "report"


async def write_report(state: State):
    r, cost = await ask("writer", common.Review, *common.writer_prompt(state["file"], state["numbered"], state["confirmed"]))
    report = common.reconcile(r or {}, state["confirmed"])     # the writer writes, but does not decide
    return {"report": report, "cost": cost, "exited_at": "report",
            "steps": [f"report: {len(report['findings'])} finding(s) in the report"]}


async def stop_early(state: State):
    """An early exit: the review ends without calling the agents that were left."""
    if not state.get("classes") and "candidates" not in state:
        where = "prefilter" if "classes" not in state else "map"
    else:
        where = "hunt" if not state.get("candidates") else "evaluation"
    return {"report": {"findings": [], "summary": "No findings."}, "exited_at": where,
            "steps": [f"stop: ends at '{where}' without calling the agents that were left"]}


def build():
    graph = StateGraph(State)
    for name, node in (("load", load), ("map", map_file), ("hunt", hunt), ("review", review),
                       ("judge", judge), ("report", write_report), ("stop", stop_early)):
        graph.add_node(name, node)
    graph.add_edge(START, "load")
    graph.add_conditional_edges("load", after_load, ["map", "stop"])
    graph.add_conditional_edges("map", after_map, ["hunt", "stop"])
    graph.add_conditional_edges("hunt", fan_out, ["review", "stop"])
    graph.add_edge("review", "judge")             # waits until ALL the reviewers have finished
    graph.add_conditional_edges("judge", after_judge, ["report", "stop"])
    graph.add_edge("report", END)
    graph.add_edge("stop", END)
    return graph.compile()


GRAPH = build()


async def review_file_async(file, run_dir, early_exits=True):
    before = len(common.tool_calls_from(Path(run_dir) / "calls.jsonl"))    # the call log belongs to the whole run
    final = await GRAPH.ainvoke({"file": file, "run_dir": str(run_dir), "early_exits": early_exits})
    return common.result(final, before)


def review_file(file, run_dir=None, early_exits=True):
    """Review one file of the case repository. Returns the findings, the steps and what it cost."""
    return asyncio.run(review_file_async(file, run_dir or common.RUNS / "single", early_exits))
