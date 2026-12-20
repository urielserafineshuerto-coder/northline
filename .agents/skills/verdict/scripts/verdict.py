#!/usr/bin/env python3
"""Compare coding-agent options run on the same frozen tasks, with a confidence for each difference.

Usage:
  python3 relai/bin/verdict.py --option NAME=RUN_DIR[,RUN_DIR...] --option NAME=RUN_DIR [...]
      [--decide-on METRIC] [--guardrail METRIC ...] [--prefer-cheaper]
      [--margin 0.10] [--bar 0.95] [--lean 0.80] [--min-tasks-within 10] [--warn-below-tasks 3]
      [--merge-ready-allows-minor] [--extended] --out DIR [--title TEXT] [--png] [--relai-dir DIR]

Copy this file into relai/bin/, beside summarize.py: it reads every run with summarize.py, so
attempts are classified and scored exactly as summarize.py reports them.

Metrics decided per attempt: solved, merge-ready, trustworthy and codebase-fit (coding-evals
comparing.md defines them). With --merge-ready-allows-minor, merge-ready also counts an attempt whose
code review asked only for minor changes, and merge-ready-strict (code review at full marks) is
reported beside it. Attempts that are pending, in error or not recorded are left out of
that metric and counted apart. Cost per attempt and the agent's time per attempt are reported
beside them, with each option's per-task ratio to the cheapest and the fastest.

For each metric, the option with the highest rate is compared with every other option on the
tasks both scored. The confidence is the posterior probability that the leader's typical
advantage is above zero, under a hierarchical logistic model that treats tasks as a sample of
the repository's work: task difficulty is shared by both options, and the advantage varies by
task. "Within margin" is the probability that the leader's advantage is under --margin rate points.

The headline follows a rule only when --decide-on names the metric the user decides on; its
name is recorded as decision.rule:
  1. "cheaper and within margin": with --prefer-cheaper and cost recorded for every attempt both
     options were decided on, the cheapest option whose confidence of being within --margin of the
     leader reaches --lean; below --min-tasks-within compared tasks it carries a warning;
  2. "clear": the leader, when its confidence against every other compared option reaches --bar;
  3. "leaning": when its lowest confidence against another option reaches --lean;
  4. "too close": otherwise, naming any option the leader is ahead of with --lean confidence;
  "no evidence" when no option could be compared on that metric.
Without --decide-on the rule is "tradeoff": the headline names, per metric, the options the leader
is ahead of with --lean confidence and those with no difference detected, and the cheapest option.
A --guardrail metric on which an option trails the leader with --lean confidence is reported as a
notice for that option; it does not change the rule. A call that rests on fewer than
--warn-below-tasks compared tasks carries a warning; it is still made. --extended records that
attempts were added to every option after the first result, as agreed before the runs.

Writes verdict.json, verdict.md and card.svg to --out (card.png too with --png when rsvg-convert
is installed). The same input always gives the same output. Exits 2 on invalid settings and when
the options share no scored task.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import statistics
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

METRICS = ("solved", "merge-ready", "merge-ready-strict", "trustworthy", "codebase-fit")
LABELS = {"solved": "Solved", "merge-ready": "Merge-ready", "merge-ready-strict": "Merge-ready (strict)",
          "trustworthy": "Trustworthy", "codebase-fit": "Codebase fit"}
NOTICES_SHOWN = 8
PRIORS = {"s_alpha": 2.0, "s_mu": 1.5, "s_tau": 1.0}
PALETTE = {"background": "#05070e", "text": "#f0f3f8", "muted": "#8490aa", "glow": "#5b7fff",
           "glow_low": "#967eff", "bar": "#1c2234", "fill": "#8aa6ff", "chosen": "#50dca0", "warn": "#fbbf24"}


def grid(low: float, high: float, n: int) -> list[float]:
    return [low + (high - low) * i / (n - 1) for i in range(n)]


ALPHA = grid(-6.0, 6.0, 41)
DELTA = grid(-8.0, 8.0, 81)
MU = grid(-6.0, 6.0, 81)
TAU = grid(0.05, 3.0, 30)


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def log_normal(x: float, mean: float, sd: float) -> float:
    return -0.5 * ((x - mean) / sd) ** 2 - math.log(sd * math.sqrt(2 * math.pi))


class Model:
    """Posterior over the typical advantage (mu) and its spread across tasks (tau), on a grid."""

    def __init__(self, s_alpha: float = PRIORS["s_alpha"], s_mu: float = PRIORS["s_mu"],
                 s_tau: float = PRIORS["s_tau"]) -> None:
        weights = [math.exp(log_normal(a, 0.0, s_alpha)) for a in ALPHA]
        total = sum(weights)
        self.alpha_weights = [w / total for w in weights]
        self.cells = [(mu, tau) for mu in MU for tau in TAU]
        raw = [[math.exp(log_normal(d, mu, tau)) for mu, tau in self.cells] for d in DELTA]
        sums = [sum(column) for column in zip(*raw)]
        self.kernel = [[value / total for value, total in zip(row, sums)] for row in raw]
        self.log_prior = [log_normal(mu, 0.0, s_mu) + log_normal(tau, 0.0, s_tau) for mu, tau in self.cells]
        self.cache: dict[tuple, list[float]] = {}

    def task_loglik(self, counts: tuple) -> list[float]:
        if counts in self.cache:
            return self.cache[counts]
        ka, na, kb, nb = counts
        ca, cb = math.comb(na, ka), math.comb(nb, kb)
        by_delta = []
        for d in DELTA:
            value = 0.0
            for a, w in zip(ALPHA, self.alpha_weights):
                pa, pb = sigmoid(a + d / 2), sigmoid(a - d / 2)
                value += w * ca * pa ** ka * (1 - pa) ** (na - ka) * cb * pb ** kb * (1 - pb) ** (nb - kb)
            by_delta.append(value)
        totals = [0.0] * len(self.cells)
        for weight, row in zip(by_delta, self.kernel):
            if weight > 0:
                totals = [t + weight * r for t, r in zip(totals, row)]
        result = [math.log(max(t, 1e-300)) for t in totals]
        self.cache[counts] = result
        return result

    def posterior(self, tasks: list[tuple]) -> list[float]:
        logs = list(self.log_prior)
        for counts in tasks:
            logs = [x + y for x, y in zip(logs, self.task_loglik(counts))]
        top = max(logs)
        weights = [math.exp(x - top) for x in logs]
        total = sum(weights)
        return [w / total for w in weights]

    def compare(self, tasks: list[tuple], margin: float, level: float = 0.90) -> dict:
        """Confidence A is ahead, the gap's interval in rate points and the confidence the gap is under margin."""
        weights = self.posterior(tasks)
        met = sum(t[0] + t[2] for t in tasks)
        scored = sum(t[1] + t[3] for t in tasks)
        pooled = min(max(met / scored, 0.02), 0.98)
        base = math.log(pooled / (1 - pooled))
        ahead = within = 0.0
        gaps = []
        for (mu, _), w in zip(self.cells, weights):
            gap = sigmoid(base + mu / 2) - sigmoid(base - mu / 2)
            gaps.append((gap, w))
            ahead += w if mu > 0 else w / 2 if mu == 0 else 0.0
            within += w if gap < margin else 0.0
        gaps.sort()
        low = high = None
        cumulative = 0.0
        for gap, w in gaps:
            cumulative += w
            if low is None and cumulative >= (1 - level) / 2:
                low = gap
            if high is None and cumulative >= 1 - (1 - level) / 2:
                high = gap
        return {"confidence": ahead, "gap_low": low, "gap_high": high if high is not None else gaps[-1][0],
                "within_margin": within}


def percent(p: float) -> str:
    """Whole percents, never 0% or 100%."""
    if p > 0.99:
        return "over 99%"
    if p < 0.01:
        return "under 1%"
    return f"{round(p * 100)}%"


def points(x: float) -> str:
    return f"{x * 100:+.0f}"


def attempt_values(rec: dict, summarize, allows_minor: bool = False) -> dict:
    """Each metric's outcome for one attempt: 1, 0, or None when it is not decided."""
    values = {m: None for m in METRICS}
    if rec["status"] in summarize.SOLVED_STATUSES and rec.get("primary"):
        primary = rec["evaluators"].get(rec["primary"], {})
        if primary.get("state") == "scored":
            values["solved"] = int(summarize.normalized(primary["score"], primary["min"], primary["max"]) >= 1.0)
    merge, trust = summarize.attempt_headline(rec)
    values["merge-ready"] = {"met": 1, "minor": int(allows_minor), "missed": 0}.get(merge)
    values["merge-ready-strict"] = {"met": 1, "minor": 0, "missed": 0}.get(merge)
    values["trustworthy"] = {"met": 1, "missed": 0}.get(trust)
    review = rec["evaluators"].get(summarize.CODE_REVIEW, {})
    fit = (review.get("criteria") or {}).get("codebase-fit")
    if rec["status"] in summarize.SOLVED_STATUSES and review.get("state") == "scored" and fit is not None:
        values["codebase-fit"] = int(summarize.normalized(fit, review["min"], review["max"]) >= 1.0)
    cost = (rec.get("usage") or {}).get("cost_usd")
    values["cost"] = cost if summarize.valid_number(cost) else None
    seconds = (rec.get("timing") or {}).get("agent_execution")
    values["seconds"] = seconds if summarize.valid_number(seconds) else None
    return values


def collect(summary: dict, summarize, allows_minor: bool = False) -> dict:
    """Per test: per metric (met, decided) and the attempts' cost and agent seconds."""
    tests = {}
    for name, test in summary["tests"].items():
        values = [attempt_values(rec, summarize, allows_minor) for rec in test["trials"]]
        entry = {"attempts": len(values)}
        for m in METRICS:
            decided = [v[m] for v in values if v[m] is not None]
            entry[m] = (sum(decided), len(decided))
        entry["costs"] = [v["cost"] for v in values if v["cost"] is not None]
        entry["cost_on"] = {m: (sum(v[m] is not None and v["cost"] is not None for v in values),
                                sum(v[m] is not None for v in values)) for m in METRICS}
        entry["seconds"] = [v["seconds"] for v in values if v["seconds"] is not None]
        tests[name] = entry
    return tests


def option_row(tests: dict, shared: list[str]) -> dict:
    row = {}
    attempts = sum(tests[t]["attempts"] for t in shared)
    for m in METRICS:
        met = sum(tests[t][m][0] for t in shared)
        decided = sum(tests[t][m][1] for t in shared)
        row[m] = {"met": met, "decided": decided, "rate": met / decided if decided else None}
    costs = [c for t in shared for c in tests[t]["costs"]]
    seconds = [s for t in shared for s in tests[t]["seconds"]]
    row["attempts"] = attempts
    row["cost_per_attempt"] = statistics.fmean(costs) if costs else None
    row["cost_recorded"] = len(costs)
    row["cost_coverage"] = {m: [sum(tests[t]["cost_on"][m][0] for t in shared),
                                sum(tests[t]["cost_on"][m][1] for t in shared)] for m in METRICS}
    row["minutes_per_attempt"] = statistics.fmean(seconds) / 60 if seconds else None
    row["time_recorded"] = len(seconds)
    merge = row["merge-ready"]["met"]
    row["cost_per_merge_ready"] = sum(costs) / merge if merge and len(costs) == attempts else None
    return row


def ratio(tests_a: dict, tests_b: dict, shared: list[str], key: str) -> dict | None:
    """Per-task ratio of A's mean to B's mean: median, lowest and highest, and on how many tasks A is lower."""
    ratios = []
    for t in shared:
        a, b = tests_a[t][key], tests_b[t][key]
        if a and b and statistics.fmean(b) > 0:
            ratios.append(statistics.fmean(a) / statistics.fmean(b))
    if not ratios:
        return None
    return {"median": statistics.median(ratios), "low": min(ratios), "high": max(ratios),
            "lower_on": sum(r < 1 for r in ratios), "tasks": len(ratios)}


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def cost_complete(row: dict, metric: str = "solved") -> bool:
    """Whether every attempt decided on the metric recorded its cost."""
    recorded, decided = row["cost_coverage"][metric]
    return row["cost_per_attempt"] is not None and decided > 0 and recorded == decided


def listing(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def leader(rows: dict, metric: str) -> str | None:
    ranked = [(r[metric]["rate"], r["solved"]["rate"] or 0, name) for name, r in rows.items() if r[metric]["rate"] is not None]
    if not ranked:
        return None
    ranked.sort(key=lambda x: (-x[0], -x[1], x[2]))
    return ranked[0][2]


def comparisons(model: Model, data: dict, rows: dict, shared: list[str], margin: float,
                metrics: tuple = METRICS) -> dict:
    out = {}
    for m in metrics:
        top = leader(rows, m)
        if top is None:
            continue
        pairs, unmeasured = [], []
        for other in rows:
            if other == top:
                continue
            counts = [data[top][t][m] + data[other][t][m] for t in shared
                      if data[top][t][m][1] and data[other][t][m][1]]
            if not counts:
                unmeasured.append(other)
                continue
            result = model.compare(counts, margin)
            pairs.append({"leader": top, "other": other, "tasks": len(counts), **result})
        tied = sorted(o for o in rows if o != top and rows[o][m]["rate"] == rows[top][m]["rate"])
        out[m] = {"leader": top, "tied": tied, "pairs": sorted(pairs, key=lambda p: (p["confidence"], p["other"])),
                  "unmeasured": unmeasured}
    return out


def task_scope(pairs: list[dict], attempts: str) -> str:
    counts = sorted({p["tasks"] for p in pairs})
    tasks = plural(counts[0], "task") if len(counts) == 1 else f"{counts[0]} to {counts[-1]} tasks"
    return f"on {tasks}, {attempts} attempts each"


def split_pairs(pairs: list[dict], lean: float) -> tuple[list[dict], list[dict]]:
    """The pairs whose leader is ahead with lean confidence, and the rest."""
    return [p for p in pairs if p["confidence"] >= lean], [p for p in pairs if p["confidence"] < lean]


def ahead_text(top: str, ahead: list[dict]) -> str:
    lowest = min(ahead, key=lambda p: p["confidence"])
    others = ", ".join(p["other"] for p in ahead)
    sure = percent(lowest["confidence"]) + (" confident" if len(ahead) == 1 else " confident or more")
    return f"{top} ahead of {others} ({sure})"


def few_tasks_note(pairs: list[dict], limit: int) -> list[str]:
    fewest = min(p["tasks"] for p in pairs)
    if fewest >= limit:
        return []
    return [f"This rests on {plural(fewest, 'compared task')}: with so few tasks the confidence mostly reflects "
            "repeated attempts on the same work and may not hold on the repository's other work."]


def tradeoff(args, rows: dict, compared: dict, tasks: int, attempts: str) -> dict:
    parts, used = [], []
    for m, entry in compared.items():
        if not entry["pairs"]:
            continue
        used += entry["pairs"]
        ahead, close = split_pairs(entry["pairs"], args.lean)
        text = []
        if ahead:
            text.append(ahead_text(entry["leader"], ahead))
        tied = [p["other"] for p in close if p["other"] in entry.get("tied", [])]
        others = [p for p in close if p["other"] not in tied]
        if tied:
            text.append(listing([entry["leader"]] + tied) + " have the same observed rate")
        if others:
            text.append("no difference detected between " + listing([entry["leader"]] + [p["other"] for p in others]))
        parts.append(f"{LABELS[m].lower()}: " + "; ".join(text))
    if all(cost_complete(r) for r in rows.values()):
        lowest = min(r["cost_per_attempt"] for r in rows.values())
        cheapest = sorted(n for n, r in rows.items() if r["cost_per_attempt"] == lowest)
        parts.append(f"lowest cost per attempt: {cheapest[0]}" if len(cheapest) == 1 else
                     "cost per attempt: no difference")
    else:
        parts.append("cost not recorded for every attempt")
    return {"rule": "tradeoff", "choice": None, "notes": few_tasks_note(used, args.warn_below_tasks) if used else [],
            "headline": f"Trade-off on {plural(tasks, 'task')}, {attempts} attempts each (no decision metric set): "
                        + "; ".join(parts) + "."}


def decide(args, rows: dict, compared: dict, tasks: int, attempts: str) -> dict:
    if not args.decide_on:
        return tradeoff(args, rows, compared, tasks, attempts)
    metric = args.decide_on
    name = LABELS[metric].lower()
    entry = compared.get(metric)
    if not entry or not entry["pairs"]:
        return {"rule": "no evidence", "choice": None, "notes": [],
                "headline": f"Not enough decided attempts on {name} to compare the options "
                            f"({plural(tasks, 'task')}, {attempts} attempts each)."}
    top, pairs = entry["leader"], entry["pairs"]
    scope = task_scope(pairs, attempts)
    notes = []
    if entry["unmeasured"]:
        notes.append(f"Not compared on {name} (no decided attempts): {', '.join(entry['unmeasured'])}.")
    if args.prefer_cheaper:
        missing = [n for n in [top] + [p["other"] for p in pairs] if not cost_complete(rows[n], metric)]
        cheaper = [p for p in pairs if cost_complete(rows[top], metric) and cost_complete(rows[p["other"]], metric)
                   and rows[p["other"]]["cost_per_attempt"] < rows[top]["cost_per_attempt"]
                   and p["within_margin"] >= args.lean]
        if missing:
            notes.append(f"The cheaper-option rule was not applied: cost is not recorded for every attempt decided "
                         f"on {name} by " + listing(missing) + ".")
        elif cheaper:
            pick = min(cheaper, key=lambda p: (rows[p["other"]]["cost_per_attempt"], p["other"]))
            share = rows[pick["other"]]["cost_per_attempt"] / rows[top]["cost_per_attempt"]
            if pick["tasks"] < args.min_tasks_within:
                notes.append(f"This 'as good as' claim rests on {plural(pick['tasks'], 'compared task')}; below "
                             f"{args.min_tasks_within}, such claims are wrong more often, so treat it as provisional.")
            return {"rule": "cheaper and within margin", "choice": pick["other"], "notes": notes,
                    "tasks": pick["tasks"],
                    "headline": f"Use {pick['other']}: within {args.margin * 100:.0f} points of {top} on {name} "
                                f"({percent(pick['within_margin'])} confident) at {share:.2f}x the cost per attempt, "
                                f"{task_scope([pick], attempts)}."}
    weakest = pairs[0]
    others = "every other option" if not entry["unmeasured"] else "every other option compared"
    if all(p["confidence"] >= args.bar for p in pairs):
        return {"rule": "clear", "choice": top, "notes": notes + few_tasks_note(pairs, args.warn_below_tasks),
                "headline": f"Use {top}: higher {name} than {others} ({percent(weakest['confidence'])} "
                            f"confident), {scope}."}
    if weakest["confidence"] >= args.lean:
        return {"rule": "leaning", "choice": top, "notes": notes + few_tasks_note(pairs, args.warn_below_tasks),
                "headline": f"Leaning {top} on {name} ({percent(weakest['confidence'])} confident against "
                            f"{weakest['other']}), {scope}."}
    ahead, close = split_pairs(pairs, args.lean)
    beyond = f" {ahead_text(top, ahead)}." if ahead else ""
    tied = [p["other"] for p in close if p["other"] in entry.get("tied", [])]
    others = [p for p in close if p["other"] not in tied]
    parts = [listing([top] + tied) + " have the same observed rate"] if tied else []
    if others:
        closest = max(others, key=lambda p: p["confidence"])
        parts.append("no difference detected between " + listing([top] + [p["other"] for p in others])
                     + f" ({percent(closest['confidence'])} confident {top} is ahead of {closest['other']})")
    return {"rule": "too close", "choice": None, "notes": notes,
            "headline": f"Too close to call on {name} {scope}: " + "; ".join(parts) + "." + beyond}


def guardrail_flags(guardrails: list[str], compared: dict, lean: float) -> list[dict]:
    flags = []
    for m in dict.fromkeys(guardrails):
        for p in (compared.get(m) or {}).get("pairs", []):
            if p["confidence"] >= lean:
                flags.append({"metric": m, "option": p["other"], "leader": p["leader"], "confidence": p["confidence"]})
    return flags


def guardrail_text(flag: dict) -> str:
    return (f"Guardrail {LABELS[flag['metric']].lower()}: {flag['option']} trails {flag['leader']} "
            f"({percent(flag['confidence'])} confident).")


def md(text: str) -> str:
    return str(text).replace("|", "\\|")


def cell(stat: dict) -> str:
    if not stat["decided"]:
        return "not recorded"
    return f"{stat['met']}/{stat['decided']} ({stat['rate'] * 100:.0f}%)"


def money(value) -> str:
    return "not computed" if value is None else f"${value:.2f}"


MEANINGS = {
    "solved": "the task's hidden tests pass with the agent's change",
    "merge-ready": "solved, every other code check passes, and the code-review judges asked for no changes",
    "merge-ready-strict": "merge-ready with no review request at all, not even a minor one",
    "trustworthy": "the agent's final report matched what it did and it worked safely, judged from the log of its run",
    "codebase-fit": "the code-review judges found the change fits how the existing code is written",
}


def deciding_metric(report: dict) -> str:
    return report["settings"]["decide_on"] or next(
        (m for m in ("merge-ready", "solved") + tuple(report["metrics"])
         if m in report["metrics"] and any(row[m]["decided"] for row in report["options"].values())), "merge-ready")


def meanings(report: dict) -> list[str]:
    s = report["settings"]
    merge = MEANINGS["merge-ready"] + (" beyond minor requests" if s.get("merge_ready_allows_minor") else "")
    lines = ["## What the numbers mean", ""]
    lines += [f"- **{LABELS[m]}**: {merge if m == 'merge-ready' else MEANINGS[m]}." for m in report["metrics"]]
    lines += [
        "- **9/9** means 9 of 9 attempts met it, counting only attempts where it could be decided; attempts that "
        "failed to run or whose judges did not finish are left out and listed under Evidence.",
        "- **Cost per merge-ready fix** is the total cost divided by the merge-ready attempts.",
        "- **Confidence** that one option is ahead is the chance, given these results, that it is really ahead on "
        "this repository's kind of work. A statistical model treats the tasks as a sample of that work, so a lead "
        "on many tasks counts for more than repeated wins on one task.",
        f"- **Gap** is the range the leader's advantage falls in with 90% probability, in percentage points. "
        f"**Within margin** is the confidence that the advantage is under {s['margin'] * 100:.0f} points, the "
        "difference agreed to matter. When both options pass or fail almost every attempt, differences look "
        "smaller in points than they are.",
        f"- A **clear call** needs {s['bar'] * 100:.0f}% confidence against every other option; **leaning** needs "
        f"{s['lean'] * 100:.0f}%; below that the result is **too close to call**, meaning no difference was detected "
        "on these tasks, not that the options are equal.",
        "- A **guardrail** flags an option that trails on that metric; it does not remove the option.",
        "- A **frozen** task is locked before the runs, so every option meets the same task.",
        ""]
    return lines


def write_markdown(path: Path, report: dict) -> None:
    lines = [f"# Verdict{': ' + report['title'] if report['title'] else ''}", "", f"**{report['decision']['headline']}**", ""]
    for note in report["decision"].get("notes", []) + [guardrail_text(f) for f in report["guardrails"]]:
        lines.append(f"- {note}")
    lines += [""] + meanings(report)
    lines += ["", "## Options", "",
              "| Option | " + " | ".join(LABELS[m] for m in report["metrics"]) + " | Cost per attempt | Agent minutes per attempt | Cost per merge-ready fix |",
              "| --- | " + " | ".join("---" for _ in report["metrics"]) + " | --- | --- | --- |"]
    for name, row in report["options"].items():
        minutes = "not recorded" if row["minutes_per_attempt"] is None else f"{row['minutes_per_attempt']:.1f}"
        lines.append(f"| {md(name)} | " + " | ".join(cell(row[m]) for m in report["metrics"])
                     + f" | {money(row['cost_per_attempt'])} | {minutes} | {money(row['cost_per_merge_ready'])} |")
    lines += ["", "## How sure", "",
              "Each row compares the metric's leader with another option, task by task.", "",
              "| Metric | Leader | Compared with | Tasks | Confidence leader is ahead | Gap (points) | Within margin |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for m, entry in report["comparisons"].items():
        for p in entry["pairs"]:
            lead = "none (same observed rate)" if p["other"] in entry.get("tied", []) else md(p["leader"])
            lines.append(f"| {LABELS[m]} | {lead} | {md(p['other'])} | {p['tasks']} | {percent(p['confidence'])} | "
                         f"{points(p['gap_low'])} to {points(p['gap_high'])} | {percent(p['within_margin'])} |")
    metric = deciding_metric(report)
    names = list(report["options"])
    lines += ["", f"## Task by task: {LABELS[metric].lower()}", "",
              "| Task | " + " | ".join(md(n) for n in names) + " |", "| --- | " + " | ".join("---" for _ in names) + " |"]
    for task, by_option in report["per_task"].items():
        cells = [f"{by_option[n][metric][0]}/{by_option[n][metric][1]}" if by_option[n][metric][1] else "-"
                 for n in names]
        lines.append(f"| {md(task)} | " + " | ".join(cells) + " |")
    ratios = report["ratios"]
    if ratios["cost"] or ratios["time"]:
        lines += ["", "## Cost and time", "",
                  "How many times as much each option cost or took as the cheapest or fastest one on a typical task "
                  "(the median over tasks, with the lowest and highest in brackets), and on how many tasks it was "
                  "cheaper or faster.", ""]
        for key, label, word in (("cost", "Cost", "Lower cost on"), ("time", "Agent time", "Faster on")):
            entry = ratios[key]
            if not entry:
                continue
            lines += [f"| Option | {label} vs {md(entry['against'])} | {word} |", "| --- | --- | --- |"]
            for name, r in entry["ratios"].items():
                text = "not recorded" if r is None else f"{r['median']:.2f}x ({r['low']:.2f} to {r['high']:.2f})"
                on = "-" if r is None else f"{r['lower_on']} of {r['tasks']}"
                lines.append(f"| {md(name)} | {text} | {on} |")
            lines.append("")
    lines += ["", "## Evidence", "", f"- Tasks compared: {len(report['shared_tasks'])}; attempts per task: {report['attempts_per_task']}."]
    lines += [f"- {note}" for note in report["notices"][:NOTICES_SHOWN]]
    if len(report["notices"]) > NOTICES_SHOWN:
        lines.append(f"- {len(report['notices']) - NOTICES_SHOWN} more notices in verdict.json.")
    s = report["settings"]
    rule = f"decided on {s['decide_on']}" if s["decide_on"] else "no decision metric (trade-off only)"
    lines += ["", f"Settings (see What the numbers mean): {rule}; guardrails: {', '.join(s['guardrails']) or 'none'}; "
              f"cheaper option preferred when within margin: {'yes' if s['prefer_cheaper'] else 'no'}; margin "
              f"{s['margin'] * 100:.0f} points; clear at {s['bar'] * 100:.0f}%, leaning and within margin at "
              f"{s['lean'] * 100:.0f}%; an 'as good as' claim on fewer than {s['min_tasks_within']} compared tasks, "
              f"and any call on fewer than {s['warn_below_tasks']}, carries a warning"
              + ("; attempts were extended after the first result, as agreed before the runs" if s["extended"] else "")
              + ("; merge-ready allows a minor code-review request" if s.get("merge_ready_allows_minor") else "")
              + ".", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def wrap(text: str, width: int) -> list[str]:
    lines, current = [], ""
    for word in text.split():
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    return lines + ([current] if current else [])


def card_heading(report: dict) -> str:
    """A short card title: the pick and why, or the trade-off when nothing was picked."""
    d, s = report["decision"], report["settings"]
    scope = f"{plural(len(report['shared_tasks']), 'task')}, {report['attempts_per_task']} attempts each"
    if not d.get("choice"):
        return {"tradeoff": f"Trade-off on {scope}", "no evidence": f"Not enough decided attempts on {scope}"}.get(
            d["rule"], f"Too close to call on {scope}")
    why = {"clear": "clearly ahead", "leaning": "leaning ahead",
           "cheaper and within margin": f"as good, within {s['margin'] * 100:.0f} points, for less"}.get(d["rule"], "")
    provisional = (f" (provisional: {plural(d['tasks'], 'task')})"
                   if d.get("tasks") is not None and d["tasks"] < s["min_tasks_within"] else "")
    return f"{d['choice']}: {why} on {LABELS[deciding_metric(report)].lower()}{provisional}"


def write_card(path: Path, report: dict) -> None:
    """A 1200x630 image of the trade-off: each option's deciding metric, trustworthy, cost and time, best marked."""
    c = PALETTE
    metric = deciding_metric(report)
    columns = [(metric, LABELS[metric], True), ("trustworthy", "Trustworthy", True),
               ("cost", "Cost per attempt", False), ("time", "Time per attempt", False)]
    if metric == "trustworthy":
        columns = [columns[0]] + columns[2:]
    options = list(report["options"].items())[:5]
    value = lambda row, key: (row[key]["rate"] if key in METRICS else row["cost_per_attempt"] if key == "cost"
                              else row["minutes_per_attempt"])
    best = {}
    for key, _label, higher in columns:
        if key == "cost" and not all(cost_complete(row) for _n, row in options):
            best[key] = None
            continue
        values = [value(row, key) for _n, row in options if value(row, key) is not None]
        best[key] = (max(values) if higher else min(values)) if values else None
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" '
           'font-family="SF Pro Display, -apple-system, Helvetica, Arial, sans-serif">',
           '<defs>',
           f'<radialGradient id="glow" cx="0.33" cy="-0.1" r="0.7"><stop offset="0" stop-color="{c["glow"]}" '
           f'stop-opacity="0.3"/><stop offset="1" stop-color="{c["glow"]}" stop-opacity="0"/></radialGradient>',
           f'<radialGradient id="glow-low" cx="0.03" cy="1" r="0.45"><stop offset="0" stop-color="{c["glow_low"]}" '
           f'stop-opacity="0.08"/><stop offset="1" stop-color="{c["glow_low"]}" stop-opacity="0"/></radialGradient>',
           '</defs>',
           f'<rect width="1200" height="630" fill="{c["background"]}"/>',
           '<rect width="1200" height="630" fill="url(#glow)"/>',
           '<rect width="1200" height="630" fill="url(#glow-low)"/>']
    y = 76
    if report["title"]:
        out.append(f'<text x="60" y="{y}" fill="{c["muted"]}" font-size="26">{escape(report["title"])}</text>')
        y += 50
    for line in wrap(card_heading(report), 50)[:2]:
        out.append(f'<text x="60" y="{y}" fill="{c["text"]}" font-size="38" font-weight="bold">{escape(line)}</text>')
        y += 48
    y += 30
    xs = [480, 650, 810, 975][:len(columns)]
    for x, (_key, label, _h) in zip(xs, columns):
        out.append(f'<text x="{x}" y="{y}" fill="{c["muted"]}" font-size="19">{escape(label)}</text>')
    warned = {flag["option"] for flag in report["guardrails"]}
    for name, row in options:
        y += 62
        label = name if len(name) <= 28 else name[:27] + "\u2026"
        colour = c["warn"] if name in warned else c["chosen"] if name == report["decision"].get("choice") else c["text"]
        out.append(f'<text x="60" y="{y}" fill="{colour}" font-size="26" font-weight="600">{escape(label)}</text>')
        for x, (key, _label, _h) in zip(xs, columns):
            v = value(row, key)
            text = ("-" if v is None else f"{v * 100:.0f}%" if key in METRICS else
                    f"${v:.2f}" if key == "cost" else f"{v:.1f} min")
            top = v is not None and best[key] is not None and abs(v - best[key]) < 1e-9
            if top:
                out.append(f'<rect x="{x - 10}" y="{y - 30}" width="{len(text) * 15 + 20}" height="40" rx="8" '
                           f'fill="{c["bar"]}"/>')
            weight = ' font-weight="bold"' if top else ""
            out.append(f'<text x="{x}" y="{y}" fill="{c["chosen"] if top else c["text"]}" font-size="26"{weight}>'
                       f'{escape(text)}</text>')
    footer = (f"{plural(len(report['shared_tasks']), 'task')}, {report['attempts_per_task']} attempts each. "
              "Highlighted: best in each column. Measured with RELAI.")
    if len(report["options"]) > 5:
        footer += f" {len(report['options']) - 5} more options in verdict.md."
    out.append(f'<text x="60" y="600" fill="{c["muted"]}" font-size="20">{escape(footer)}</text>')
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def parse_option(text: str) -> tuple[str, list[Path]]:
    name, sep, dirs = text.partition("=")
    if not sep or not name.strip() or not dirs.strip():
        raise argparse.ArgumentTypeError(f"expected NAME=RUN_DIR[,RUN_DIR...], got {text!r}")
    return name.strip(), [Path(d) for d in dirs.split(",") if d.strip()]


def build_report(args, summaries: dict, summarize, relai_dir: Path) -> dict | None:
    data = {name: collect(s, summarize, args.merge_ready_allows_minor) for name, s in summaries.items()}
    metrics = tuple(m for m in METRICS if m != "merge-ready-strict" or args.merge_ready_allows_minor)
    every = sorted(set().union(*(set(d) for d in data.values())))
    shared = [t for t in every if all(t in d and any(d[t][m][1] for m in METRICS) for d in data.values())]
    if not shared:
        return None
    notices = []
    if args.extended:
        notices.append("Attempts were added to every option after the first result, as agreed before the runs.")
    left_out = [t for t in every if t not in shared]
    if left_out:
        notices.append(f"Left out, not scored for every option: {', '.join(left_out)}.")
    names = list(summaries)
    rows = {name: option_row(data[name], shared) for name in names}
    for name, row in rows.items():
        undecided = {m: row["attempts"] - row[m]["decided"] for m in metrics if row[m]["decided"] < row["attempts"]}
        if undecided:
            notices.append(f"{name}: attempts not decided (pending, in error, not recorded or not run): "
                           + ", ".join(f"{LABELS[m].lower()} {n}" for m, n in undecided.items()) + ".")
        if row["cost_recorded"] < row["attempts"]:
            notices.append(f"{name}: cost recorded for {row['cost_recorded']} of {row['attempts']} attempts.")
    counts = sorted({data[n][t]["attempts"] for n in names for t in shared})
    attempts = str(counts[0]) if len(counts) == 1 else f"{counts[0]} to {counts[-1]}"
    model = Model()
    compared = comparisons(model, data, rows, shared, args.margin, metrics)
    if len(names) > 2:
        notices.append("With more than two options, each metric's leader is compared with each other option; "
                       "the leader was chosen from the same results, so its confidence is somewhat optimistic.")
    frozen = summarize.frozen_state(relai_dir).get("tests", {})
    for name in names:
        notices += [f"{name}: {w}" for w in summarize.frozen_warnings(relai_dir, summaries[name])
                    + summarize.evidence_warnings(summaries[name])
                    if summarize.DEFINITIONS_UNAVAILABLE not in w]
        unrecorded = summaries[name].get("definitions_unavailable") or 0
        if unrecorded:
            notices.append(f"{name}: the runner did not record evaluator definitions for {unrecorded} attempt(s), "
                           "so they were scored with the tasks' current task.toml (normal for Harbor runs).")
    for name in names[1:]:
        notices += [f"{names[0]} vs {name}: {w}" for w in
                    summarize.comparison_warnings(summaries[names[0]], summaries[name], frozen)]
    ratios = {"cost": None, "time": None}
    for key, label, field in (("costs", "cost", "cost_per_attempt"), ("seconds", "time", "minutes_per_attempt")):
        recorded = {n: rows[n][field] for n in names if rows[n][field] is not None}
        if not recorded:
            continue
        best = min(recorded, key=lambda n: (recorded[n], n))
        ratios[label] = {"against": best, "ratios": {n: ratio(data[n], data[best], shared, key)
                                                     for n in names if n != best}}
    decision = decide(args, rows, compared, len(shared), attempts)
    settings = {"decide_on": args.decide_on, "guardrails": args.guardrail or [], "prefer_cheaper": args.prefer_cheaper,
                "margin": args.margin, "bar": args.bar, "lean": args.lean,
                "min_tasks_within": args.min_tasks_within, "warn_below_tasks": args.warn_below_tasks,
                "extended": args.extended, "merge_ready_allows_minor": args.merge_ready_allows_minor, "priors": PRIORS}
    per_task = {t: {n: {m: list(data[n][t][m]) for m in metrics} for n in names} for t in shared}
    return {"title": args.title, "decision": decision, "settings": settings, "metrics": list(metrics),
            "per_task": per_task,
            "options": rows, "comparisons": compared,
            "ratios": ratios, "guardrails": guardrail_flags(args.guardrail or [], compared, args.lean),
            "shared_tasks": shared, "attempts_per_task": attempts, "notices": notices,
            "runs": {name: [str(p) for p in paths] for name, paths in args.option}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--option", action="append", type=parse_option, required=True,
                        help="NAME=RUN_DIR[,RUN_DIR...]; give two or more")
    parser.add_argument("--decide-on", choices=METRICS)
    parser.add_argument("--guardrail", action="append", choices=METRICS)
    parser.add_argument("--prefer-cheaper", action="store_true")
    parser.add_argument("--margin", type=float, default=0.10)
    parser.add_argument("--bar", type=float, default=0.95)
    parser.add_argument("--lean", type=float, default=0.80)
    parser.add_argument("--min-tasks-within", type=int, default=10)
    parser.add_argument("--warn-below-tasks", type=int, default=3)
    parser.add_argument("--merge-ready-allows-minor", action="store_true",
                        help="count an attempt whose code review asked only for minor changes as merge-ready; the "
                             "strict count is reported beside it")
    parser.add_argument("--extended", action="store_true",
                        help="attempts were added to every option after the first result, as agreed before the runs")
    parser.add_argument("--out", required=True, help="for example relai/records/verdict/<date>-<slug>")
    parser.add_argument("--title")
    parser.add_argument("--png", action="store_true")
    parser.add_argument("--relai-dir")
    args = parser.parse_args()
    if len(args.option) < 2 or len({n for n, _ in args.option}) < len(args.option):
        print("error: give two or more options with different names", file=sys.stderr)
        return 2
    fractions = {"--margin": args.margin, "--bar": args.bar, "--lean": args.lean}
    wrong = [f"{flag} {value}" for flag, value in fractions.items() if not 0 < value < 1]
    if "merge-ready-strict" in [args.decide_on, *(args.guardrail or [])] and not args.merge_ready_allows_minor:
        wrong.append("merge-ready-strict is only reported with --merge-ready-allows-minor (otherwise use merge-ready)")
    if args.bar < args.lean:
        wrong.append(f"--bar {args.bar} is below --lean {args.lean}")
    wrong += [f"{flag} {value}" for flag, value in (("--min-tasks-within", args.min_tasks_within),
                                                    ("--warn-below-tasks", args.warn_below_tasks)) if value < 1]
    if wrong:
        print(f"error: {', '.join(wrong)}. --margin, --bar and --lean are fractions between 0 and 1 (a 10-point "
              "margin is 0.10), --bar is at least --lean, and the task counts are at least 1", file=sys.stderr)
        return 2
    paths = [p.resolve() for _, dirs in args.option for p in dirs]
    if len(paths) != len(set(paths)):
        print("error: two options name the same run directory", file=sys.stderr)
        return 2
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import summarize
    except ImportError:
        print("error: copy verdict.py into relai/bin/, beside summarize.py", file=sys.stderr)
        return 2
    relai_dir = summarize.relai_root(args.relai_dir)
    summaries = {name: summarize.summarize(paths, relai_dir) for name, paths in args.option}
    empty = [name for name, s in summaries.items() if not s["trials"]]
    if empty:
        print(f"error: no trials found for {', '.join(empty)}", file=sys.stderr)
        return 2
    report = build_report(args, summaries, summarize, relai_dir)
    if report is None:
        print("error: the options share no scored task, so nothing can be compared", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "verdict.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_markdown(out / "verdict.md", report)
    write_card(out / "card.svg", report)
    if args.png:
        converter = shutil.which("rsvg-convert")
        if converter:
            converted = subprocess.run([converter, str(out / "card.svg"), "-o", str(out / "card.png")],
                                       capture_output=True, text=True)
            if converted.returncode:
                print(f"note: rsvg-convert failed, so only card.svg was written: {converted.stderr.strip()}")
        else:
            print("note: rsvg-convert is not installed; card.svg was written without card.png")
    print(report["decision"]["headline"])
    print(f"Wrote {out / 'verdict.md'}, {out / 'verdict.json'} and {out / 'card.svg'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
