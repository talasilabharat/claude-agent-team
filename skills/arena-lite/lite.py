#!/usr/bin/env python3
"""arena-lite bookkeeping: a small, cheap tournament of Claude helper agents on one task.

Idea from the arena skill (github.com/Jakeschincariol/arena-skill, MIT) but rebuilt to cost far less:
  - 8 competitors by default (4 to 16), not 100;
  - per match ONE critic (reads both answers) and ONE judge - no separate attacker per side, no defend round;
  - every answer has a word limit; the skill tells Claude to run competitors and critics on the cheaper model.
Calls for N competitors: N + 2 x (N - 1)  ->  4: 10, 8: 22, 16: 46  (the arena skill: 16: 91, 100: 595).

Standard library only. No internet. Writes only inside .arena-lite/ in the current folder.

Commands (run from the same folder every time):
  lite.py plan  [--agents N]                     what it will cost; writes nothing
  lite.py init  --task-file F [--agents N] [--seed S] [--baseline-file B] [--words W]
  lite.py next                                   what to do now (phase, briefs to run, or DONE)
  lite.py advance                                read the judges' verdicts, start the next round
  lite.py winner                                 champion, its card, the critiques it survived
  lite.py status                                 where the run is
"""
import argparse
import json
import os
import random
import re
import sys
import time

ROOT = ".arena-lite"
LATEST = os.path.join(ROOT, "LATEST")

CARDS = [
    "Work from first principles: restate the goal, then build the answer step by step.",
    "Start from the end result the user wants and work backwards.",
    "Look for the simplest answer that fully works; cut everything else.",
    "Think like a careful expert reviewer: anticipate every objection and close it.",
    "Use a concrete example first, then generalise from it.",
    "List the 3 riskiest assumptions, check each, then answer.",
    "Compare two different approaches briefly and pick the stronger one.",
    "Write for a busy, non-technical reader: plain words, clear structure.",
    "Focus on what could go wrong and design the answer to be safe by default.",
    "Be bold: propose the best possible answer, not the most common one.",
    "Use a checklist: requirements in the task, each one met explicitly.",
    "Think like the person who will use this tomorrow: practical, ready to act.",
    "Find the core trade-off in the task and make a clear decision on it.",
    "Draft fast, then critique your own draft once and improve it.",
    "Prefer evidence and exact facts from the task over general advice.",
    "Structure first: an outline, then fill each part concisely.",
]

BRIEF_COMPETITOR = """You are competitor {agent} of {n} in a small tournament. Every competitor got exactly the same task.
Your strategy card (follow it): {card}

THE TASK
{task}

Rules:
- Write your complete answer to the task in the file {out} (create it). Nothing else goes in that file.
- At most {words} words, unless the task itself needs longer output (for example code or a document); then be as short as the task allows.
- Do not change any other file. Do not read other competitors' files.
- Reply with one line only: "done".
"""

BRIEF_CRITIC = """You are the critic for one match of a tournament. Two answers were written for the same task.

THE TASK
{task}

ANSWER A: read the file {a}
ANSWER B: read the file {b}

Write to the file {out} (create it), at most 250 words:
- For A: its 3 most serious weaknesses or errors (with the exact part), and 1 real strength.
- For B: the same.
Judge only against the task. Do not change any other file. Reply with one line only: "done".
"""

BRIEF_JUDGE = """You are the judge for one match of a tournament.

THE TASK
{task}

{rubric}

ANSWER A: read the file {a}
ANSWER B: read the file {b}
CRITIQUE of both: read the file {crit} (check it yourself; the critic can be wrong)

Write to the file {out} (create it): two or three sentences on why, then as the very last line exactly
WINNER: A
or
WINNER: B
Do not change any other file. Reply with one line only: "done".
"""

BRIEF_FINAL = """Two answers to the same task are below, in random order. Compare them on the task only.

THE TASK
{task}

{rubric}

ANSWER A: read the file {a}
ANSWER B: read the file {b}

Write to the file {out} (create it): a score out of 10 for each with one line of reason, then as the very last line
exactly WINNER: A or WINNER: B. Do not change any other file. Reply with one line only: "done".
"""

RUBRIC = """How to judge (in this order): 1) correct and true to the task, nothing invented; 2) meets every requirement the task states;
3) useful: the reader can act on it; 4) clear and no longer than needed. A shorter answer wins a tie."""


def calls(n):
    return n + 2 * (n - 1)


def die(msg):
    print(msg)
    sys.exit(1)


def load():
    if not os.path.exists(LATEST):
        die("No arena-lite run here. Run init first (in the folder where you want .arena-lite).")
    with open(LATEST, encoding="utf-8") as fh:
        d = fh.read().strip()
    with open(os.path.join(d, "state.json"), encoding="utf-8") as fh:
        return json.load(fh)


def save(s):
    p = os.path.join(s["dir"], "state.json")
    with open(p + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(s, fh, indent=1)
    os.replace(p + ".tmp", p)


def done_file(p):
    return os.path.exists(p) and os.path.getsize(p) > 0


def task_text(s):
    with open(os.path.join(s["dir"], "task.md"), encoding="utf-8") as fh:
        return fh.read().strip()


def pair(alive, rnd):
    alive = alive[:]
    rnd.shuffle(alive)
    bye = alive.pop() if len(alive) % 2 else None
    return [{"a": alive[i], "b": alive[i + 1]} for i in range(0, len(alive), 2)], bye


def write_brief(s, name, text):
    p = os.path.join(s["dir"], "briefs", name + ".md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def sol(s, c):
    return os.path.abspath(os.path.join(s["dir"], "out", "c%d.md" % c))


def cmd_plan(a):
    n = a.agents
    print(f"{n} competitors, {max(1, (n - 1).bit_length())} rounds, {calls(n)} helper calls "
          f"({n} answers + {n - 1} critiques + {n - 1} judges), +1 if there is an answer to beat.")


def cmd_init(a):
    if not 2 <= a.agents <= 16:
        die("Use between 2 and 16 competitors.")
    with open(a.task_file, encoding="utf-8") as fh:
        task = fh.read().strip()
    if not task:
        die("The task file is empty.")
    seed = a.seed if a.seed is not None else random.randrange(1, 10 ** 6)
    d = os.path.join(ROOT, time.strftime("run-%Y%m%d-%H%M%S"))
    for sub in ("briefs", "out"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "task.md"), "w", encoding="utf-8") as fh:
        fh.write(task + "\n")
    baseline = None
    if a.baseline_file:
        with open(a.baseline_file, encoding="utf-8") as fh:
            baseline = os.path.abspath(os.path.join(d, "baseline.md"))
            with open(baseline, "w", encoding="utf-8") as out:
                out.write(fh.read())
    rnd = random.Random(seed)
    cards = rnd.sample(CARDS, a.agents) if a.agents <= len(CARDS) else [rnd.choice(CARDS) for _ in range(a.agents)]
    s = {"dir": d, "n": a.agents, "seed": seed, "words": a.words, "cards": cards, "phase": "spawn", "round": 0,
         "alive": list(range(1, a.agents + 1)), "matches": [], "bye": None, "history": [], "baseline": baseline,
         "final": None, "champion": None}
    save(s)
    with open(LATEST, "w", encoding="utf-8") as fh:
        fh.write(d)
    print(f"Run ready in {d} (seed {seed}). {calls(a.agents) + (1 if baseline else 0)} helper calls in total. Next: lite.py next")


def jobs(s):
    """Briefs still to run for the current phase: [(job id, brief path, model)]."""
    task, out = task_text(s), os.path.join(s["dir"], "out")
    todo = []
    if s["phase"] == "spawn":
        for c in range(1, s["n"] + 1):
            o = sol(s, c)
            if not done_file(o):
                todo.append(("c%d" % c, write_brief(s, "c%d" % c, BRIEF_COMPETITOR.format(
                    agent=c, n=s["n"], card=s["cards"][c - 1], task=task, out=o, words=s["words"])), "sonnet"))
    elif s["phase"] in ("critic", "judge"):
        for i, m in enumerate(s["matches"], 1):
            mid = "r%dm%d" % (s["round"], i)
            crit = os.path.abspath(os.path.join(out, mid + ".critic.md"))
            if s["phase"] == "critic" and not done_file(crit):
                todo.append((mid + ".critic", write_brief(s, mid + ".critic", BRIEF_CRITIC.format(
                    task=task, a=sol(s, m["a"]), b=sol(s, m["b"]), out=crit)), "sonnet"))
            judge = os.path.abspath(os.path.join(out, mid + ".judge.md"))
            if s["phase"] == "judge" and not done_file(judge):
                todo.append((mid + ".judge", write_brief(s, mid + ".judge", BRIEF_JUDGE.format(
                    task=task, rubric=RUBRIC, a=sol(s, m["a"]), b=sol(s, m["b"]), crit=crit, out=judge)), "default"))
    elif s["phase"] == "final":
        o = os.path.abspath(os.path.join(out, "final.md"))
        if not done_file(o):
            flip = random.Random(s["seed"]).random() < 0.5
            a, b = (s["baseline"], sol(s, s["champion"])) if flip else (sol(s, s["champion"]), s["baseline"])
            s["final"] = {"champion_is": "B" if flip else "A"}
            save(s)
            todo.append(("final", write_brief(s, "final", BRIEF_FINAL.format(task=task, rubric=RUBRIC, a=a, b=b, out=o)), "default"))
    return todo


def verdict(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = [ln.strip() for ln in fh.read().strip().splitlines() if ln.strip()]
        m = re.fullmatch(r"\**WINNER:\s*([AB])\**", lines[-1], re.I) if lines else None
        return m.group(1).upper() if m else None
    except OSError:
        return None


def cmd_next(_a):
    s = load()
    if s["phase"] == "done":
        print("DONE. Run: lite.py winner")
        return
    todo = jobs(s)
    if todo:
        print(f"PHASE {s['phase']} (round {s['round']}): {len(todo)} helper(s) to run, at most 8 per message.")
        print("For each: Agent tool, subagent_type general-purpose, model as shown, prompt "
              "'Read <brief> and follow it exactly. It is your whole brief.'")
        for jid, p, model in todo:
            print(f"  {jid}  model={model}  brief={os.path.abspath(p)}")
        return
    if s["phase"] == "spawn":
        s["round"], s["phase"] = 1, "critic"
        s["matches"], s["bye"] = pair(s["alive"], random.Random(s["seed"] + 1))
        save(s)
        print(f"All {s['n']} answers are in. Round 1: {len(s['matches'])} matches. Run lite.py next")
    elif s["phase"] == "critic":
        s["phase"] = "judge"
        save(s)
        print("Critiques are in. Run lite.py next for the judges.")
    elif s["phase"] == "judge":
        print("Judges are in. Run lite.py advance")
    elif s["phase"] == "final":
        s["phase"] = "done"
        save(s)
        print("DONE. Run: lite.py winner")


def cmd_advance(_a):
    s = load()
    if s["phase"] != "judge" or jobs(s):
        die("Not ready: run lite.py next and finish the judges first.")
    winners, bad = [], []
    for i, m in enumerate(s["matches"], 1):
        mid = "r%dm%d" % (s["round"], i)
        v = verdict(os.path.join(s["dir"], "out", mid + ".judge.md"))
        if v is None:
            bad.append(mid)
            continue
        w, l = (m["a"], m["b"]) if v == "A" else (m["b"], m["a"])
        winners.append(w)
        s["history"].append({"round": s["round"], "match": mid, "winner": w, "loser": l})
    if bad:
        for mid in bad:
            os.remove(os.path.join(s["dir"], "out", mid + ".judge.md"))
        die("No clear 'WINNER: A/B' line from: " + ", ".join(bad) + ". Removed; run lite.py next to re-run those judges.")
    if s["bye"]:
        winners.append(s["bye"])
    s["alive"] = winners
    if len(winners) == 1:
        s["champion"] = winners[0]
        s["phase"] = "final" if s["baseline"] else "done"
        save(s)
        print(f"Round {s['round']} done: 1 left - competitor {winners[0]}. " +
              ("Run lite.py next for the check against the earlier answer." if s["baseline"] else "Run lite.py winner"))
        return
    s["round"] += 1
    s["phase"] = "critic"
    s["matches"], s["bye"] = pair(winners, random.Random(s["seed"] + s["round"]))
    save(s)
    print(f"Round {s['round'] - 1} done: {len(winners)} of {s['n']} left. Run lite.py next")


def cmd_winner(_a):
    s = load()
    if not s["champion"]:
        die("No winner yet. Run lite.py next.")
    c = s["champion"]
    print(f"Champion: competitor {c}  card: {s['cards'][c - 1]}")
    print(f"Answer: {sol(s, c)}")
    for h in s["history"]:
        if h["winner"] == c:
            print(f"  round {h['round']}: beat competitor {h['loser']}  critique: "
                  f"{os.path.abspath(os.path.join(s['dir'], 'out', h['match'] + '.critic.md'))}")
    if s["baseline"] and s["final"]:
        v = verdict(os.path.join(s["dir"], "out", "final.md"))
        print(f"Against the earlier answer: {'the champion won' if v == s['final']['champion_is'] else 'the EARLIER answer won'} "
              f"(details: {os.path.abspath(os.path.join(s['dir'], 'out', 'final.md'))})")
    print(f"Full record: {os.path.abspath(s['dir'])}")


def cmd_status(_a):
    s = load()
    print(f"run {s['dir']}: phase {s['phase']}, round {s['round']}, {len(s['alive'])} of {s['n']} left, champion {s['champion']}")


def main():
    p = argparse.ArgumentParser(description="arena-lite bookkeeping")
    sub = p.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("plan")
    x.add_argument("--agents", type=int, default=8)
    x = sub.add_parser("init")
    x.add_argument("--task-file", required=True)
    x.add_argument("--agents", type=int, default=8)
    x.add_argument("--seed", type=int)
    x.add_argument("--baseline-file")
    x.add_argument("--words", type=int, default=400)
    for c in ("next", "advance", "winner", "status"):
        sub.add_parser(c)
    a = p.parse_args()
    {"plan": cmd_plan, "init": cmd_init, "next": cmd_next, "advance": cmd_advance, "winner": cmd_winner,
     "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    main()
