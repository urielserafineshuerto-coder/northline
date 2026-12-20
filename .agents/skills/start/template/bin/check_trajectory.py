#!/usr/bin/env python3
"""Check an ATIF trajectory: Harbor's own validator plus the RELAI turn rules.

Usage:
  python3 relai/bin/check_trajectory.py <trajectory.json|trajectory.atif.jsonl> [--turns N] [--previous earlier.json]
                                         [--no-harbor] [--json]

Rules on top of Harbor's schema: every user step except a closing one is answered by at least
one agent step before the next user step; every tool call has a result in the same step; with --turns,
the number of user steps matches; with --previous (an earlier snapshot of the same run),
the earlier steps are an exact prefix. Warns when nothing shows a real model call.
For Harbor suites, the optional schema validator runs through `uv tool run` (the Harbor release in relai.toml [harbor].version); --no-harbor skips it. Native suites run shared checks without Harbor.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import HARBOR_PYTHON, Report, harbor_version, runner_settings, relai_root, load_trajectory


def message_text(message) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):
        return " ".join(str(part.get("text", "")) for part in message if isinstance(part, dict))
    return ""


def harbor_validate(path: Path, version: str | None, report: Report) -> None:
    if not version:
        report.warn("relai.toml has no valid [harbor].version, so Harbor's schema validator did not run")
        return
    if not shutil.which("uv"):
        report.warn("uv not found, so Harbor's schema validator did not run")
        return
    validator = (["atif.cli", "validate", str(path.resolve())] if path.suffix == ".jsonl" else
                 ["harbor.utils.trajectory_validator", str(path), "--no-validate-images"])
    command = ["uv", "tool", "run", "--python", HARBOR_PYTHON, "--from", f"harbor=={version}",
               "python", "-m", *validator]
    try:
        ran = subprocess.run(command, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        report.warn("Harbor's validator timed out")
        return
    if ran.returncode:
        detail = (ran.stdout + ran.stderr).strip()[-2000:]
        report.error(f"Harbor's ATIF validator rejected it:\n{detail}")


def check(doc: dict, report: Report, turns: int | None, previous: dict | None) -> None:
    if not isinstance(doc, dict):
        report.error("not a JSON object")
        return
    version = str(doc.get("schema_version", ""))
    if not version.startswith("ATIF-v"):
        report.error(f"schema_version is {version!r}; expected an ATIF version such as 'ATIF-v1.7'")
    v2 = version.startswith("ATIF-v2.")
    if v2 and not isinstance(doc.get("trajectory_id"), str):
        report.error("use consolidated ATIF v2 JSONL records")
        return
    agent = doc.get("agent") or {}
    if not isinstance(agent, dict) or not agent.get("name"):
        report.error("agent.name is required")
        return
    if not v2 and not agent.get("version"):
        report.error("agent.name and agent.version are required")
    steps = doc.get("steps")
    if not isinstance(steps, list) or not steps:
        report.error("steps must be a non-empty list")
        return
    first = doc.get("first_step_id", 1) if v2 else 1
    if type(first) is not int or first < 1 or not all(isinstance(step, dict) for step in steps):
        report.error("invalid first_step_id or step object")
        return
    for index, step in enumerate(steps, start=first):
        if step.get("step_id") != index:
            report.error(f"step {index}: step_id is {step.get('step_id')!r}; expected consecutive ids starting at {first}")
            break

    user_steps = [s for s in steps if s.get("source") == "user"]
    if not user_steps:
        report.error("no user step; record each input the agent received as a user step")
    if turns is not None and len(user_steps) != turns:
        report.error(f"expected {turns} user turns, found {len(user_steps)}")

    message_key, calls_key = ("content", "actions") if v2 else ("message", "tool_calls")
    answered = True
    for index, step in enumerate(steps):
        if step.get("source") != "user":
            continue
        following = []
        for later in steps[index + 1:]:
            if later.get("source") == "user":
                break
            following.append(later)
        if not any(s.get("source") == "agent" for s in following):
            preview = message_text(step.get(message_key))[:80]
            if index == len(steps) - 1 or not any(s.get("source") == "user" for s in steps[index + 1:]):
                report.note(f"the last user step ({preview!r}) has no reply; fine if it ends the conversation")
                continue
            answered = False
            report.error(f"user step {step.get('step_id')} ({preview!r}) has no agent step after it")
    agent_steps = [s for s in steps if s.get("source") == "agent"]
    if answered and agent_steps and not any(message_text(s.get(message_key)).strip() or s.get(calls_key)
                                            for s in agent_steps):
        report.warn("every agent step is empty; check the recorder captures the agent's messages")

    for step in agent_steps:
        if v2:
            for action in step.get("actions") or []:
                if not isinstance(action, dict) or not action.get("action_id") or not action.get("name"):
                    report.error(f"step {step.get('step_id')}: expected action_id and name")
                elif action.get("type") in (None, "tool") and not action.get("output") and not action.get("error"):
                    report.warn(f"step {step.get('step_id')}: tool call {action['name']} has no recorded output")
            continue
        calls = step.get("tool_calls") or []
        results = {r.get("source_call_id") for r in ((step.get("observation") or {}).get("results") or [])}
        for call in calls:
            call_id = call.get("tool_call_id")
            if not call_id:
                report.error(f"step {step.get('step_id')}: a tool call has no tool_call_id")
            elif call_id not in results:
                report.warn(f"step {step.get('step_id')}: tool call {call.get('function_name')} ({call_id}) "
                            "has no result in the same step")

    metrics = doc.get("final_metrics") or {}
    token_keys = (("total_input_tokens", "total_output_tokens") if v2
                  else ("total_prompt_tokens", "total_completion_tokens"))
    model_key = "model" if v2 else "model_name"
    real_model = (agent.get(model_key) or any(s.get(model_key) or s.get("metrics") for s in agent_steps)
                  or isinstance(metrics, dict) and any(isinstance(metrics.get(k), int) and metrics[k] > 0
                                                       for k in token_keys))
    if not real_model:
        report.warn("nothing shows a real model call (no model_name, step metrics or token totals); "
                    "record what the model reports so a stubbed model would stand out")

    if previous is not None:
        if v2 and previous.get("trajectory_id") != doc["trajectory_id"]:
            report.error("the earlier snapshot has a different root trajectory")
        if v2:
            children = {t["trajectory_id"]: t["steps"] for t in doc.get("subtrajectories", [])}
            for child in previous.get("subtrajectories", []):
                prior = child["steps"]
                current = children.get(child["trajectory_id"])
                if current is None or current[:len(prior)] != prior:
                    report.error("the earlier snapshot's subtrajectory steps are not an exact prefix")
        earlier = previous.get("steps") or []
        if steps[:len(earlier)] != earlier:
            report.error("the earlier snapshot's steps are not an exact prefix; the recorder rewrote history")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trajectory")
    parser.add_argument("--turns", type=int, help="expected number of user turns")
    parser.add_argument("--previous", help="an earlier snapshot of the same trajectory")
    parser.add_argument("--no-harbor", action="store_true", help="skip Harbor's schema validator")
    parser.add_argument("--relai-dir", help="suite configuration; native runners skip Harbor schema validation")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    path = Path(args.trajectory)
    report = Report()
    try:
        doc = load_trajectory(path)
    except (OSError, ValueError) as exc:
        report.error(f"cannot read JSON: {exc}")
        return report.emit(f"trajectory {path}", args.json)
    previous = None
    if args.previous:
        try:
            previous = load_trajectory(Path(args.previous))
        except (OSError, ValueError) as exc:
            print(f"error: cannot read --previous {args.previous}: {exc}", file=sys.stderr)
            return 2
        if not isinstance(previous, dict):
            print(f"error: --previous {args.previous} is not a trajectory object", file=sys.stderr)
            return 2
    check(doc, report, args.turns, previous)
    try:
        relai_dir = relai_root(args.relai_dir)
        kind, _ = runner_settings(relai_dir)
    except (ValueError, OSError) as exc:
        report.error(str(exc))
    else:
        if not args.no_harbor and kind == "harbor":
            harbor_validate(path, harbor_version(relai_dir), report)
        elif kind == "native":
            report.note("native runner: shared ATIF checks ran; optional Harbor schema validator skipped")
    return report.emit(f"trajectory {path}", args.json)


if __name__ == "__main__":
    sys.exit(main())
