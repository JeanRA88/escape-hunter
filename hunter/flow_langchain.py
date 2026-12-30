"""
ESCAPE HUNTER IN LANGCHAIN: the same flow, written as a chain.

The six agents are the ones in flow_langgraph.py: the same questions, the same model,
the same checks without a model. What changes is how they are linked:

  - There is no graph. There is a chain: what comes out of one step goes into the
    next. In LangChain that is written with a bar:  step_1 | step_2
  - Nobody merges the state. Each step receives the whole dictionary and returns the
    whole dictionary with its own part added, summed by hand.
  - Red and Blue work one after the other, not at the same time.
  - The early exits are branches (RunnableBranch): "if nothing is left to look at,
    stop; otherwise, go on".

It shows what LangGraph provides that has to be done by hand here, and it checks that
the two versions reach the same findings.

Use:
    python -m hunter.review app/contacts_read.py --flow langchain
"""
import asyncio
from pathlib import Path

from langchain_core.runnables import RunnableBranch, RunnableLambda

from hunter import common
from hunter import flow_langgraph as agents     # the six agents come from there; only the linking changes here

LISTS = ("assessments", "cost", "steps")        # what grows step by step


def link(agent):
    """Turns an agent (which returns only what changes) into a step of the chain (which returns everything)."""
    async def step(state):
        change = await agent(state)
        new = {**state, **change}
        for name in LISTS:                      # in LangGraph the graph adds these up; here, by hand
            new[name] = state.get(name, []) + change.get(name, [])
        return new
    return RunnableLambda(step)


async def review_all(state):
    """The two reviewers of each suspicion, one after the other."""
    new = dict(state)
    for candidate in state["candidates"]:
        for role in ("a", "b"):
            order = {k: state[k] for k in ("file", "numbered", "permissions", "log")}
            order |= {"candidate": candidate, "role": role,
                      "can_read": state["helpers"].get(candidate["function"], [])}
            change = await agents.review(order)
            for name in LISTS:
                new[name] = new.get(name, []) + change.get(name, [])
    return new


stop = link(agents.stop_early)

# The whole chain. Each RunnableBranch is: (condition, what to do if it holds), and otherwise the last item.
CHAIN = link(agents.load) | RunnableBranch(
    (lambda s: agents.after_load(s) == "stop", stop),
    link(agents.map_file) | RunnableBranch(
        (lambda s: agents.after_map(s) == "stop", stop),
        link(agents.hunt) | RunnableBranch(
            (lambda s: not s["candidates"], stop),
            RunnableLambda(review_all) | link(agents.judge) | RunnableBranch(
                (lambda s: agents.after_judge(s) == "stop", stop),
                link(agents.write_report),
            ),
        ),
    ),
)


async def review_file_async(file, run_dir, early_exits=True):
    before = len(common.tool_calls_from(Path(run_dir) / "calls.jsonl"))
    final = await CHAIN.ainvoke({"file": file, "run_dir": str(run_dir), "early_exits": early_exits})
    return common.result(final, before)


def review_file(file, run_dir=None, early_exits=True):
    """Review one file of the case repository. Returns the findings, the steps and what it cost."""
    return asyncio.run(review_file_async(file, run_dir or common.RUNS / "single", early_exits))
