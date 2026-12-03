#!/usr/bin/env python3
"""enigma-bench — agent-task benchmark harness for enigma-foundry.

STATUS: scaffolding (2026-12-03). Plumbing (endpoint metadata, task timing,
checks, results journal) is real. Scenario types beyond `scripted-chat` are
deliberate stubs pending design conversation with the operator.

Design contract (docs/foundry-next-cycle-plan.md §4):
  primary metric  = successfully completed agent tasks per hour
  weights         = completion 30 / correctness 25 / tool-reliability 15 /
                    concurrency 15 / memory-stability 10 / latency 5
  every candidate faces the SAME scenarios; verdicts compare against the
  current baseline, never against published numbers.

Usage:
  enigma-bench list
  enigma-bench run --scenario bench/scenarios/smoke-chat.yaml [--endpoint URL]
  enigma-bench show <results.json>
"""
import argparse
import concurrent.futures as cf
import datetime
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(HERE, "results")
DEFAULT_ENDPOINT = "http://localhost:8000"
ALIAS = "enigma/default"  # foundry contract — never parameterize


def http_json(url, payload=None, timeout=120):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


# ---------------------------------------------------------------- server info
def server_snapshot(endpoint):
    """Everything we want recorded with every run for comparability."""
    snap = {"endpoint": endpoint, "alias": ALIAS}
    try:
        models = http_json(f"{endpoint}/v1/models")
        snap["served"] = [m["id"] for m in models.get("data", [])]
    except Exception as e:
        snap["served_error"] = str(e)
    try:
        metrics = urllib.request.urlopen(f"{endpoint}/metrics", timeout=10).read().decode()
        m = re.search(r"cache_config_info\{([^}]*)\}", metrics)
        if m:
            snap["cache_config"] = dict(
                kv.split("=", 1) for kv in m.group(1).split(",") if "=" in kv)
    except Exception as e:
        snap["metrics_error"] = str(e)
    return snap


# ------------------------------------------------------------- task executors
def run_scripted_chat(endpoint, task):
    """One chat completion + expectation checks. The only implemented type —
    proves the pipe end-to-end (timing, usage capture, checks, results)."""
    t0 = time.monotonic()
    resp = http_json(f"{endpoint}/v1/chat/completions", {
        "model": ALIAS,
        "messages": task["messages"],
        "max_tokens": task.get("max_tokens", 1024),
        "temperature": task.get("temperature", 0.0),
    }, timeout=task.get("timeout_secs", 120))
    dur = time.monotonic() - t0
    msg = resp["choices"][0]["message"]
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning") or ""  # reasoning models: answer may lag
    usage = resp.get("usage", {})
    failures = []
    if not content and task.get("require_content", True):
        failures.append("empty content (reasoning consumed the budget?) "
                        f"finish_reason={resp['choices'][0].get('finish_reason')}")
    for needle in task.get("expect_contains", []):
        if needle not in content:
            failures.append(f"missing: {needle!r}")
    for needle in task.get("expect_not_contains", []):
        if needle in content:
            failures.append(f"forbidden present: {needle!r}")
    for pat in task.get("expect_regex", []):
        if not re.search(pat, content):
            failures.append(f"regex miss: {pat!r}")
    return {"task": task["id"], "ok": not failures, "failures": failures,
            "duration_s": round(dur, 3), "usage": usage,
            "content_chars": len(content), "reasoning_chars": len(reasoning)}


def run_repo_task(task):
    """STUB — real repo defect-repair / feature / review tasks. Needs the
    design conversation: which repos, how edits are validated, isolation
    (worktrees?), and how an agent runner (goose headless) is wired in."""
    raise NotImplementedError(
        "repo-task scenario type is a stub pending operator design conversation")


RUNNERS = {"scripted-chat": run_scripted_chat, "repo-task": run_repo_task}


# ------------------------------------------------------------------ commands
def cmd_run(args):
    import yaml
    with open(args.scenario) as f:
        scen = yaml.safe_load(f)
    scen_type = scen.get("type", "scripted-chat")
    if scen_type not in RUNNERS:
        sys.exit(f"unknown scenario type: {scen_type}")
    runner = RUNNERS[scen_type]

    snap = server_snapshot(args.endpoint)
    print(f"scenario: {scen['id']}  type={scen_type}  endpoint={args.endpoint}")
    print(f"served:   {snap.get('served') or snap.get('served_error')}")

    tasks = []
    for task in scen.get("tasks", []):
        tasks += [task] * int(task.get("repeat", 1))
    if not tasks:
        sys.exit("scenario has no tasks")
    workers = int(scen.get("concurrency", 1))

    results, t0 = [], time.monotonic()
    if workers == 1:
        for task in tasks:
            try:
                results.append(runner(args.endpoint, task))
            except NotImplementedError as e:
                sys.exit(f"blocked: {e}")
            except Exception as e:
                results.append({"task": task["id"], "ok": False,
                                "failures": [f"error: {e}"], "duration_s": None})
            print(f"  {results[-1]['task']:<28} ok={results[-1]['ok']} "
                  f"{results[-1]['duration_s']}s")
    else:
        with cf.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(runner, args.endpoint, t): t for t in tasks}
            for fut in cf.as_completed(futs):
                try:
                    results.append(fut.result())
                except Exception as e:
                    results.append({"task": futs[fut]["id"], "ok": False,
                                    "failures": [f"error: {e}"], "duration_s": None})
    wall = time.monotonic() - t0

    passed = sum(1 for r in results if r["ok"])
    run = {
        "run_id": datetime.datetime.now().strftime("%Y%m%d-%H%M%S"),
        "scenario": scen["id"], "type": scen_type, "concurrency": workers,
        "server": snap, "wall_s": round(wall, 3),
        "tasks_total": len(results), "tasks_passed": passed,
        "tasks_per_hour": round(passed / wall * 3600, 2) if wall else None,
        "durations_s": [r["duration_s"] for r in results if r["duration_s"]],
        "results": results,
    }
    os.makedirs(RESULTS_DIR, exist_ok=True)
    out = os.path.join(RESULTS_DIR, f"{run['run_id']}-{scen['id']}.json")
    with open(out, "w") as f:
        json.dump(run, f, indent=2)
    print(f"\npassed {passed}/{len(results)}  wall={wall:.1f}s  "
          f"tasks/hour={run['tasks_per_hour']}\nresults: {out}")
    return 0 if passed == len(results) else 1


def cmd_list(_args):
    for f in sorted(os.listdir(os.path.join(HERE, "scenarios"))):
        if f.endswith(".yaml"):
            print(f)


def cmd_show(args):
    with open(args.results) as f:
        run = json.load(f)
    print(f"run {run['run_id']}  scenario={run['scenario']}  "
          f"conc={run['concurrency']}  passed={run['tasks_passed']}/{run['tasks_total']}  "
          f"wall={run['wall_s']}s  tasks/hour={run['tasks_per_hour']}")
    for r in run["results"]:
        if not r["ok"]:
            print(f"  FAIL {r['task']}: {r['failures']}")


def main():
    p = argparse.ArgumentParser(prog="enigma-bench")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    r = sub.add_parser("run")
    r.add_argument("--scenario", required=True)
    r.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    r.set_defaults(fn=cmd_run)
    s = sub.add_parser("show")
    s.add_argument("results")
    s.set_defaults(fn=cmd_show)
    args = p.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
