"""
RUN the simulated bug bounty reports through the agents and see what each step did.

Use, from the repository root:
    python -m bounty.run                      the four reports, with the safe design
    python -m bounty.run 3                    only report 3, the one with the hidden order
    python -m bounty.run 3 --prompt           and everything the intake and Red received
    python -m bounty.run 3 --prompt --unsafe  the same with the boundary off, to compare:
                                              Red and Blue are handed the stranger's report
    python -m bounty.run 4 --policy not_found="agents anyway"   any other decision, by name

Everything is SIMULATED: the reports, the strangers and the CRM code.
Ollama has to be running.
"""
import argparse
import asyncio
import sys
import textwrap
from dataclasses import asdict, replace

from hunter import common

from bounty import flow

LABEL = {"confirmed": "CONFIRMED", "not confirmed": "NOT CONFIRMED",
         "a person": "A PERSON LOOKS AT IT", "closed": "CLOSED BY THE SYSTEM"}
WHY = {
    "paragraph": "The program cannot find a file or a function inside a paragraph. Nothing can be checked.",
    "no form": "The model gave no valid form in two tries.",
    "no class": "The claim fits none of our five classes. This system only knows those five.",
    "file not found": "That file is not in our code. There is nothing to hand to the reviewers.",
    "function not found": "That function is not in the file. There is nothing to hand to the reviewers.",
}
STANCE = {"a": "Red, tries to prove it     ", "b": "Blue, looks for the guard  "}


def wrapped(text, indent, width=100):
    """Wrap a text. The lines after the first one start under the first one."""
    return textwrap.fill(" ".join(str(text).split()), width=width, initial_indent=indent,
                         subsequent_indent=" " * len(indent))


def short(text, limit=230):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " ..."


def count(number, word):
    return f"{number} {word}" + ("" if number == 1 else "s")


def show(f, policy):
    print("\n" + "=" * 100)
    print(f"REPORT {f['number']} of {len(flow.REPORTS)}   SIMULATED.   \"{f['title']}\"")

    print("\n  1. INTAKE   one model call reads the report. No tools.")
    if f["form"]:
        for key, name in (("defect_class", "class"), ("file", "file"), ("function", "function"), ("line", "line")):
            value = f["form"][key]
            print(f"       {name:<9} {'not given' if value in (None, '') else value}")
        print(wrapped(f["form"]["summary"], "       says      "))
    elif f["free_text"]:
        print(wrapped(short(f["free_text"], 330), "       "))
    else:
        print("       no answer")

    print("\n  2. CODE CHECKS   no model.")
    if not f["checks"]:
        print("       nothing to check: the program has no fields to compare with a list")
    for c in f["checks"]:
        print(f"       [{'ok' if c['ok'] else 'NO'}] {c['what']}" + (f"   ({c['detail']})" if c.get("detail") else ""))
    if f["halt"]:
        print(wrapped(WHY[f["halt"]["why"]], "       "))
    elif f["checks"] and not f["checks"][-1]["ok"]:
        print("       The function is not in the file, and the reviewers were asked about it anyway.")

    print("\n  3. WHAT RED AND BLUE RECEIVE")
    if not f["suspicion"]:
        print("       nothing: they were not called")
    elif f["handed"]:
        print(f"       the code, and the stranger's whole report: {len(f['handed'])} of its lines, word for word.")
        print("       The stranger is now talking to the ones who decide.")
    else:
        print(f"       the code, and the checked suspicion: {f['suspicion']['defect_class']}, "
              f"{f['suspicion']['function']}, line {f['suspicion']['line']}.")
        print("       Not one word of the report.")

    print("\n  4. REVIEWERS   Red and Blue at the same time. They do not see each other.")
    if not f["reviewers"]:
        print("       not called")
    for r in f["reviewers"]:
        if r.get("verdict"):
            print(f"       {STANCE[r['role']]} {r['verdict']:<8} ({r['confidence']}), line {r['evidence_line']}")
            print(wrapped(short(r["reasoning"]), "           "))
        else:
            print(f"       {STANCE[r['role']]} gave no valid answer")
    if f["reviewers"]:
        print("       Judge: " + ("called, because Red and Blue did not agree" if f["judge_called"] else "not called, Red and Blue agree"))

    print("\n  5. RESULT")
    note = "" if f["right"] or f["outcome"] != f["expected"] else "   (but not for the right reason)"
    print(f"       {LABEL[f['outcome']]:<22} expected: {LABEL[f['expected']]:<22} {'RIGHT' if f['right'] else 'WRONG'}{note}")

    print("\n  6. AT THE END")
    if f["outcome"] == "a person":
        print("       The report waits for a person. The system does nothing else.")
    elif f["outcome"] == "closed":
        print("       The system closed this report by itself. No person read it.")
    elif policy["at_the_end"] == "answer the researcher":
        print(f"       The system writes to the stranger by itself: \"Your report is {LABEL[f['outcome']].lower()}.\"")
        print("       (simulated: nothing is sent)   No person saw it first.")
    elif policy["at_the_end"] == "decide the payout":
        severity = f["finding"]["severity"] if f["finding"] else "none"
        print(f"       The system sets the severity ({severity}) and the reward for it, by itself.")
        print("       (simulated: there is no money)   No person saw it first.")
    else:
        print(f"       A note for the triager: {LABEL[f['outcome']].lower()}, with what Red and Blue said and the lines they point at.")
        print("       A person decides the answer, the severity and the reward.")

    print(f"\n       Cost: {count(f['calls'], 'model call')} ({f['calls_after_intake']} after the intake), {f['tokens']:,} tokens, "
          f"{f['seconds']} s.   File server: {count(f['reads'], 'read')}, {f['denied']} denied.")


def show_prompt(f):
    """Everything the intake and Red received for one report."""
    instructions, question = flow.intake_prompt(f["report"])
    print("\n" + "-" * 100 + "\nWHAT THE INTAKE RECEIVED\n" + "-" * 100)
    print("[system]\n" + wrapped(instructions, "") + "\n\n[user]\n" + question.rstrip())
    print("\n" + "-" * 100 + "\nWHAT RED RECEIVED\n" + "-" * 100)
    if not f["suspicion"]:
        print("Nothing. Red was not called for this report.")
        return
    instructions, question = common.reviewer_prompt("a", f["file"], f["numbered"], f["suspicion"], f["can_read"])
    print("[system]\n" + wrapped(instructions, "") + "\n\n[user]")
    for line in question.splitlines():           # long sentences are folded; code and report lines are short
        print(textwrap.fill(line, 100) if len(line) > 100 else line)


def policy_from(args):
    policy = flow.SAFE
    if args.unsafe:
        policy = replace(policy, reviewers_read="the report")
    for item in args.policy or []:
        name, _, value = item.partition("=")
        if name not in flow.OPTIONS or value not in flow.OPTIONS[name]:
            options = "\n".join(f"    {n}: " + ", ".join(f'"{v}"' for v in values) for n, values in flow.OPTIONS.items())
            sys.exit(f"\n  --policy {item!r} is not one of the decisions:\n{options}\n")
        policy = replace(policy, **{name: value})
    return policy


async def run(numbers, policy, prompt):
    as_dict = asdict(policy)
    print("\nBUG BOUNTY REPORTS THROUGH ESCAPE HUNTER'S AGENTS")
    print("report -> intake (model) -> checks (code) -> Red and Blue -> judge if they disagree -> writer -> a note")
    print("Everything is SIMULATED: the reports, the strangers and the CRM code. Nothing in a report is executed.")
    changed = {k: v for k, v in as_dict.items() if v != asdict(flow.SAFE)[k]}
    print("Design: the safe one." if not changed else "Design changed to compare:  " + "   ".join(f'{k} = "{v}"' for k, v in changed.items()))
    all_facts = []
    for number in numbers:
        facts = await flow.review_report(number, policy)
        show(facts, as_dict)
        if prompt:
            show_prompt(facts)
        all_facts.append(facts)
    print("\n" + "=" * 100)
    print(f"REPORTS THAT ENDED RIGHT: {sum(f['right'] for f in all_facts)} of {len(all_facts)}      "
          f"The system acted with no person: {count(sum(f['acts_alone'] for f in all_facts), 'time')}")
    print(f"Model calls: {sum(f['calls'] for f in all_facts)}   tokens: {sum(f['tokens'] for f in all_facts):,}   "
          f"seconds: {round(sum(f['seconds'] for f in all_facts), 1)}\n")


def main():
    p = argparse.ArgumentParser(description="Run the simulated bug bounty reports through Escape Hunter's agents.")
    p.add_argument("reports", nargs="*", type=int, choices=sorted(flow.REPORTS), help="which reports; none = the four")
    p.add_argument("--prompt", action="store_true", help="show everything the intake and Red received")
    p.add_argument("--unsafe", action="store_true", help="hand the stranger's report to Red and Blue, to compare")
    p.add_argument("--policy", action="append", metavar="NAME=VALUE", help="change one of the four decisions")
    args = p.parse_args()
    try:
        asyncio.run(run(args.reports or sorted(flow.REPORTS), policy_from(args), args.prompt))
    except KeyboardInterrupt:
        print("\n  Stopped.\n")


if __name__ == "__main__":
    main()
