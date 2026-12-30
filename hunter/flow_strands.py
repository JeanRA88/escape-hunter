"""
ESCAPE HUNTER IN STRANDS: the same flow, with Strands agents.

In Strands an agent is an object: it is given a model, instructions and, if it needs
them, tools. Here each of the six is an Agent. The order is set by a plain program,
top to bottom, with its "if nothing is left to look at, stop".

The questions, the forms of the answers and the checks without a model are the same as
in the other two versions: they come from common.py.

Use:
    python -m hunter.review app/contacts_read.py --flow strands
"""
import asyncio
import time
from pathlib import Path

from mcp import StdioServerParameters, stdio_client
from strands import Agent
from strands.models.ollama import OllamaModel
from strands.tools.mcp import MCPClient

from hunter import common


def model(seed=1, temperature=0.0, max_tokens=common.MAX_OUTPUT_TOKENS):
    # max_tokens: the most it may write. think=False: answer without thinking aloud.
    return OllamaModel("http://localhost:11434", model_id=common.MODEL, temperature=temperature, max_tokens=max_tokens,
                       options={"num_ctx": 8192, "seed": seed}, additional_args={"think": False})


async def ask(agent, schema, instructions, question, seed=1, max_tokens=common.MAX_OUTPUT_TOKENS, tools=None):
    """
    A Strands agent answers, and the answer must have the form `schema`.
    Same rules as in the other versions: a limit on text, a limit on time and a second try.
    """
    costs, answer = [], None
    for attempt in range(2):
        who = Agent(model=model(seed + attempt, 0.0 if attempt == 0 else 0.4, max_tokens),
                    system_prompt=instructions, tools=tools or [], callback_handler=None)
        start = time.perf_counter()
        try:
            r = await asyncio.wait_for(who.invoke_async(question, structured_output_model=schema),
                                       common.TIMEOUT_SECONDS * (2 if tools else 1))
        except Exception:          # it ran out of time, or returned something that does not fit the form
            r = None
        took = time.perf_counter() - start
        usage = r.metrics.accumulated_usage if r else {}
        cycles = max(r.metrics.cycle_count, 1) if r else 1     # each cycle is one model call
        costs += [{"agent": agent, "tokens_in": usage.get("inputTokens", 0) // cycles,
                   "tokens_out": usage.get("outputTokens", 0) // cycles, "seconds": round(took / cycles, 2)}
                  for _ in range(cycles)]
        if r and r.structured_output is not None and r.stop_reason != "max_tokens":
            answer = r.structured_output.model_dump()
            break
    return answer, costs


async def review(state, candidate, role):
    """One reviewer looks at ONE suspicion. It does not know what the other one says."""
    agent = common.AGENT_OF_ROLE[role]
    can_read = state["helpers"].get(candidate["function"], [])
    instructions, question = common.reviewer_prompt(role, state["file"], state["numbered"], candidate, can_read)
    seed = 1 if role == "a" else 2
    if not can_read:
        answer, cost = await ask(agent, common.Assessment, instructions, question, seed)
    else:
        # Its own file server, started under ITS name: that is where its list is.
        program, arguments = common.server_command(agent, state["permissions"], state["log"])
        server = MCPClient(lambda: stdio_client(StdioServerParameters(command=program, args=arguments)))
        with server:
            read = [t for t in server.list_tools_sync() if t.tool_name == "read_file"]
            answer, cost = await ask(agent, common.Assessment, instructions, question, seed, tools=read)
    said = f"{answer['verdict']} ({answer['confidence']})" if answer else "gave no valid answer"
    return ({"role": role, "function": candidate["function"], **(answer or {"verdict": None})}, cost,
            f"reviewer {role.upper()} on {candidate['function']}: {said}")


async def review_file_async(file, run_dir, early_exits=True):
    before = len(common.tool_calls_from(Path(run_dir) / "calls.jsonl"))
    permissions, log, helpers = common.prepare(file, run_dir)
    raw, numbered = await asyncio.to_thread(common.read_file, file, permissions, log)
    s = {"file": file, "permissions": str(permissions), "log": str(log), "helpers": helpers,
         "raw": raw, "numbered": numbered, "cost": [], "assessments": [],
         "steps": [f"load: {len(raw.splitlines())} lines read through the file server"]}

    def stop(where):
        s.update(report={"findings": [], "summary": "No findings."}, exited_at=where)
        s["steps"].append(f"stop: ends at '{where}' without calling the agents that were left")
        return common.result(s, before)

    if early_exits and common.has_no_data_access(raw):
        return stop("prefilter")

    # 1. Map
    r, cost = await ask("map", common.Triage, *common.map_prompt(file, numbered))
    s["classes"] = r["applicable"] if r else list(common.CLASSES)
    s["cost"] += cost
    s["steps"].append(f"map: {', '.join(s['classes']) or 'no class applies'}")
    if early_exits and not s["classes"]:
        return stop("map")

    # 2. Hunt
    r, cost = await ask("hunt", common.Hunt, *common.hunt_prompt(
        file, numbered, s["classes"] or list(common.CLASSES), common.functions_in(raw)), max_tokens=1500)
    s["candidates"], s["discarded"] = common.suspicions(r, raw, helpers)
    s["cost"] += cost
    s["steps"].append("hunt: " + (", ".join(f"{c['function']} ({c['defect_class']})" for c in s["candidates"]) or "no suspicion"))
    if not s["candidates"]:
        return stop("hunt")

    # 3 and 4. Red and Blue on each suspicion, at the same time
    for assessment, cost, step in await asyncio.gather(
            *(review(s, c, role) for c in s["candidates"] for role in ("a", "b"))):
        s["assessments"].append(assessment)
        s["cost"] += cost
        s["steps"].append(step)

    # 5. The judge: only if they do not agree
    s["confirmed"] = []
    for c in s["candidates"]:
        said = [a for a in s["assessments"] if a["function"] == c["function"] and a.get("verdict")]
        verdicts = {a["verdict"] for a in said}
        if early_exits and len(said) == 2 and len(verdicts) == 1:
            decision = verdicts.pop()
            s["steps"].append(f"judge {c['function']}: A and B agree ({decision}), the judge is not called")
        else:
            r, cost = await ask("judge", common.Ruling, *common.judge_prompt(file, numbered, c, said))
            s["cost"] += cost
            decision = r["verdict"] if r else "real"      # if the judge fails, it is left for a person to look at
            s["steps"].append(f"judge {c['function']}: the judge decides {decision}")
        if decision == "real":
            s["confirmed"].append(c)
    if early_exits and not s["confirmed"]:
        return stop("evaluation")

    # 6. The writer
    r, cost = await ask("writer", common.Review, *common.writer_prompt(file, numbered, s["confirmed"]))
    s["cost"] += cost
    s["report"] = common.reconcile(r or {}, s["confirmed"])     # the writer writes, but does not decide
    s["exited_at"] = "report"
    s["steps"].append(f"report: {len(s['report']['findings'])} finding(s) in the report")
    return common.result(s, before)


def review_file(file, run_dir=None, early_exits=True):
    """Review one file of the case repository. Returns the findings, the steps and what it cost."""
    return asyncio.run(review_file_async(file, run_dir or common.RUNS / "single", early_exits))
