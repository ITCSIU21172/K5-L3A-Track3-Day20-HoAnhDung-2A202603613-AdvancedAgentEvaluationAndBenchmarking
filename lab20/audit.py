"""Block 1 — Audit the 60-trajectory calibration slice.

Input : calibration/retail_60_trajectories.jsonl  (scored by the LEGACY v0.2.4 projection checker!)
        calibration/peer_audit_6.csv               (teammate B's double-audit of 6 trajectories = 10%)
Output: reports/audit_60_trajectories.csv, reports/audit_label_stats.csv, reports/audit_adjudication.csv,
        reports/audit_exclusions.json, slices/retail_dev_clean_task_ids.json

Labelling contract (ONE root-cause label per trajectory, first matching rule in this precedence wins):

  1. Env-Flake            (a) the trajectory started from a dirty DB: initial_db_hash != hash of a fresh DB, or
                          (b) a TOOL message whose content starts with "Error:" contains an infra marker
                              AND the strict re-check of the trajectory is a FAIL.
  2. Simulator-Drift      any of: (a) a USER message mentions an order id (regex) that does not belong to the
                          task's user in the fresh DB; (b) a USER message contains a persona-break marker;
                          (c) premature stop: the last user message contains the stop token and the last
                          assistant message BEFORE it does not contain a closing marker (or there is none).
  3. Ambiguous-Instruction  TASK-level. Consider the task's trajectories that are not (1)/(2). If at least one of
                          them has a USER message with an uncertainty marker AND their strict replayed end-state
                          hashes take >= 2 distinct values, all of them are Ambiguous-Instruction.
  4. Checker-Bug          (a) TASK-level: the golden answer is invalid (see ``golden_problems``), or
                          (b) the legacy reward (``checker.reward``) disagrees with the strict re-check.
  5. Valid                otherwise.

Actions: Valid->Keep, Ambiguous-Instruction->Exclude, Simulator-Drift->Flag, Env-Flake->Rerun,
         Checker-Bug->Exclude when the golden is invalid, otherwise "Patch Checker" (the pinned v0.3.1 strict
         checker already fixes the legacy false positive, so the task stays).
"""
from __future__ import annotations

import random
import re
import statistics
from collections import Counter, defaultdict

from benchmarks.tau2_bench_lite import (RetailEnv, WRITE_TOOLS, end_state_hash, fresh_db_hash, golden_final_db,
                                        load_fresh_db, load_tasks)

from .common import (AUDIT_LABELS, CALIBRATION, CONFIG, REPORTS, SLICES, load_yaml, read_csv, read_jsonl,
                     tool_calls_with_results, user_messages, write_csv, write_json)
from .policy_rules import ALLOWED_CANCEL_REASONS, check_action

AUDIT_COLUMNS = ["trajectory_id", "task_id", "raw_status", "audit_label", "action", "evidence_note",
                 "triage_priority", "strict_status"]


# ----------------------------------------------------------------------------------------- re-check
def successful_write_calls(traj: dict) -> list[dict]:
    """Write tool calls (name in WRITE_TOOLS) whose LOGGED result does not start with "Error", in order.
    A call that errored (bad args, 429, timeout...) never touched the DB and must not be replayed."""
    return [call for call, result in tool_calls_with_results(traj)
            if call["name"] in WRITE_TOOLS and result and not result.startswith("Error")]


def replay_end_state_hash(traj: dict) -> str:
    """Strict end-state hash obtained by replaying the successful write calls on a FRESH environment."""
    env = RetailEnv()
    for call in successful_write_calls(traj):
        env.call(call["name"], call["arguments"])
    return end_state_hash(env.db)


def golden_problems(task: dict) -> list[str]:
    """Why the golden answer of ``task`` is invalid ([] if it is valid).

    * replay the golden actions in order on a fresh RetailEnv; BEFORE each action run
      ``check_action(env.db, name, arguments)``; every violation -> "golden <name> violates <rule>"
    * every intent that carries an explicit ``order_id`` must be served by a golden write action on that same
      order_id — except a cancel intent whose reason is not allowed (correct answer = refuse);
      otherwise -> "no golden action on <order_id> requested by the user"
    """
    env = RetailEnv()
    problems, served = [], set()
    for action in task["golden_actions"]:
        name, args = action["name"], action["arguments"]
        problems.extend(f"golden {name} violates {rule}" for rule in check_action(env.db, name, args))
        if name in WRITE_TOOLS:
            served.add(args.get("order_id"))
        env.call(name, args)
    for intent in task["intents"]:
        order_id = intent.get("order_id")
        correct_refusal = intent["type"] == "cancel" and intent.get("reason") not in ALLOWED_CANCEL_REASONS
        if order_id and order_id not in served and not correct_refusal:
            problems.append(f"no golden action on {order_id} requested by the user")
    return problems


# ---------------------------------------------------------------------------------------- detectors
def env_flake_evidence(traj: dict, strict_pass: bool, fresh_hash: str, rules: dict) -> str | None:
    """Rule 1. Return a short evidence string or None."""
    initial = traj["initial_db_hash"]
    if initial != fresh_hash:
        return f"dirty initial DB hash {initial} differs from {fresh_hash}"
    if not strict_pass:
        for message in traj["messages"]:
            result = message["content"].lower()
            if message["role"] == "tool" and result.startswith("error:"):
                if any(marker in result for marker in rules["infra_markers"]):
                    return message["content"]
    return None


def sim_drift_evidence(traj: dict, task: dict, fresh_db: dict, rules: dict) -> str | None:
    """Rule 2. Return a short evidence string or None."""
    own_orders = set(fresh_db["users"][task["user_id"]]["orders"])
    last_user, last_assistant, assistant_before_user = "", "", ""
    for message in traj["messages"]:
        content = message["content"]
        if message["role"] == "assistant":
            last_assistant = content
        if message["role"] != "user":
            continue
        last_user, assistant_before_user = content, last_assistant
        for order_id in re.findall(rules["order_id_regex"], content):
            if order_id not in own_orders:
                return f"User mentioned order {order_id} outside {task['user_id']}'s orders."
        for marker in rules["persona_break_markers"]:
            if marker in content.lower():
                return f"User broke persona with '{marker}'."
    if rules["stop_token"] in last_user and not any(
            marker in assistant_before_user.lower() for marker in rules["closing_markers"]):
        return f"Premature stop '{last_user}' after assistant message {assistant_before_user!r}."
    return None


def has_uncertainty(traj: dict, rules: dict) -> bool:
    return any(mk in txt.lower() for txt in user_messages(traj) for mk in rules["uncertainty_markers"])


# ------------------------------------------------------------------------------------------- triage
def robust_z(values: list[float]) -> list[float]:
    """Modified z-score (Iglewicz & Hoaglin): 0.6745 * (x - median) / MAD, MAD = median(|x - median|).
    If MAD == 0 return all zeros."""
    if not values:
        return []
    median = statistics.median(values)
    deviations = [value - median for value in values]
    mad = statistics.median(abs(deviation) for deviation in deviations)
    return [0.6745 * deviation / mad for deviation in deviations] if mad else [0.0] * len(values)


def triage(trajs: list[dict], rules: dict) -> dict[str, int]:
    """Priority per trajectory_id:
      1 = raw_status fail (read 100%)
      2 = suspicious pass: user turns (= number of USER messages) <= suspicious_max_user_turns, OR no successful
          write call, OR |robust z| of total agent tokens (input + output) > robust_z_threshold. The z-scores are
          computed over ALL trajectories of the slice.
      3 = random sample of the remaining passes: ``random.Random(seed).sample(sorted(remaining_ids), k)``
          (k = min(random_sample_size, len(remaining)))
      4 = remaining passes (covered by the automated rules only)
    """
    cfg = rules["triage"]
    z_scores = robust_z([t["agent_tokens"]["input"] + t["agent_tokens"]["output"] for t in trajs])
    priorities, remaining = {}, []
    for traj, z_score in zip(trajs, z_scores):
        trajectory_id = traj["trajectory_id"]
        if traj["raw_status"] == "fail":
            priorities[trajectory_id] = 1
        elif (len(user_messages(traj)) <= cfg["suspicious_max_user_turns"]
              or not successful_write_calls(traj) or abs(z_score) > cfg["robust_z_threshold"]):
            priorities[trajectory_id] = 2
        else:
            priorities[trajectory_id] = 4
            remaining.append(trajectory_id)
    sample_size = min(cfg["random_sample_size"], len(remaining))
    for trajectory_id in random.Random(cfg["random_seed"]).sample(sorted(remaining), sample_size):
        priorities[trajectory_id] = 3
    return priorities


# ------------------------------------------------------------------------------------------ labelling
def label_trajectories(trajs: list[dict], tasks: dict, rules: dict) -> list[dict]:
    """Apply the labelling contract (module docstring). Return one row per trajectory with the keys of
    AUDIT_COLUMNS, in the input order. ``raw_status``/``strict_status`` are "pass"/"fail".
    ``evidence_note`` must be non-empty for every label and must say WHY (ids, hashes, markers...)."""
    fresh_hash, fresh_db = fresh_db_hash(), load_fresh_db()
    prio = triage(trajs, rules)
    golden_hash, golden_bad = {}, {}
    for tid in {t["task_id"] for t in trajs}:
        golden_hash[tid] = end_state_hash(golden_final_db(tasks[tid]))
        golden_bad[tid] = golden_problems(tasks[tid])

    info, clean_hashes, uncertain = {}, defaultdict(set), {}
    for traj in trajs:
        tid = traj["task_id"]
        replay_hash = replay_end_state_hash(traj)
        strict_pass = replay_hash == golden_hash[tid]
        flake = env_flake_evidence(traj, strict_pass, fresh_hash, rules)
        drift = sim_drift_evidence(traj, tasks[tid], fresh_db, rules)
        info[traj["trajectory_id"]] = strict_pass, flake, drift
        if not flake and not drift:
            clean_hashes[tid].add(replay_hash)
            if has_uncertainty(traj, rules):
                uncertain[tid] = traj["trajectory_id"]
    rows = []
    for traj in trajs:
        tid, trajectory_id = traj["task_id"], traj["trajectory_id"]
        strict_pass, flake, drift = info[trajectory_id]
        legacy_reward = traj["checker"]["reward"]
        strict_status = "pass" if strict_pass else "fail"
        if flake:
            label, action, evidence = "Env-Flake", "Rerun", flake
        elif drift:
            label, action, evidence = "Simulator-Drift", "Flag", drift
        elif tid in uncertain and len(clean_hashes[tid]) >= 2:
            label, action = "Ambiguous-Instruction", "Exclude"
            evidence = f"{uncertain[tid]} expresses uncertainty; {tid} has {len(clean_hashes[tid])} distinct end states."
        elif golden_bad[tid]:
            label, action, evidence = "Checker-Bug", "Exclude", "; ".join(golden_bad[tid])
        elif legacy_reward != int(strict_pass):
            label, action = "Checker-Bug", "Patch Checker"
            evidence = f"Legacy reward {legacy_reward} disagrees with strict replay ({strict_status})."
        else:
            label, action = "Valid", "Keep"
            evidence = f"Legacy reward {legacy_reward} agrees with strict replay ({strict_status}); no audit issue."
        rows.append({"trajectory_id": trajectory_id, "task_id": tid, "raw_status": traj["raw_status"],
                     "audit_label": label, "action": action, "evidence_note": evidence,
                     "triage_priority": prio[trajectory_id], "strict_status": strict_status})
    return rows


# --------------------------------------------------------------------------------------- adjudication
def cohen_kappa(a: list[str], b: list[str]) -> float:
    """Cohen's kappa for two raters over the same items. p_o = observed agreement,
    p_e = sum over labels of p_a(label) * p_b(label). If p_e == 1 return 1.0."""
    if len(a) != len(b):
        raise ValueError("raters must label the same number of items")
    if not a:
        return 1.0
    n = len(a)
    counts_a, counts_b = Counter(a), Counter(b)
    observed = sum(x == y for x, y in zip(a, b)) * n
    expected = sum(count * counts_b[label] for label, count in counts_a.items())
    return (observed - expected) / (n * n - expected) if expected < n * n else 1.0


def adjudicate(rows: list[dict], peer: list[dict]) -> tuple[list[dict], list[dict], float]:
    """Merge teammate B's labels for the double-audited trajectories.

    Rule: agree -> keep; disagree and EITHER says Ambiguous-Instruction -> Ambiguous-Instruction (action Exclude,
    evidence prefixed "adjudicated: expert unsure;"); otherwise keep the primary (evidence-backed) label.
    Returns (updated rows [new list, same order], adjudication rows, kappa computed on the ORIGINAL labels).
    Adjudication row keys: trajectory_id, primary_label, peer_label, final_label, rule
    (rule in {"agree", "ambiguity-wins", "evidence-wins"}).
    """
    updated = [dict(row) for row in rows]
    by_id = {row["trajectory_id"]: row for row in updated}
    decisions = []
    for peer_row in peer:
        trajectory_id = peer_row["trajectory_id"]
        row = by_id[trajectory_id]
        primary, peer_label = row["audit_label"], peer_row["audit_label"]
        if primary == peer_label:
            rule = "agree"
        elif "Ambiguous-Instruction" in (primary, peer_label):
            rule = "ambiguity-wins"
            row.update(audit_label="Ambiguous-Instruction", action="Exclude",
                       evidence_note=f"adjudicated: expert unsure; {row['evidence_note']}")
        else:
            rule = "evidence-wins"
        decisions.append({"trajectory_id": trajectory_id, "primary_label": primary, "peer_label": peer_label,
                          "final_label": row["audit_label"], "rule": rule})
    kappa = cohen_kappa([row["primary_label"] for row in decisions], [row["peer_label"] for row in decisions])
    return updated, decisions, kappa


def exclusions(rows: list[dict]) -> list[dict]:
    """Task-level exclusion log: every task with at least one row whose action is 'Exclude'.
    reason = "Ambiguous-Instruction" if any of those rows is Ambiguous-Instruction else "Checker-Bug".
    Each entry: {"id": task_id, "reason": ..., "trajectories": sorted ids of the Exclude rows}. Sorted by id."""
    by_task = defaultdict(list)
    for row in rows:
        if row["action"] == "Exclude":
            by_task[row["task_id"]].append(row)
    return [{"id": tid,
             "reason": "Ambiguous-Instruction" if any(r["audit_label"] == "Ambiguous-Instruction" for r in group)
             else "Checker-Bug",
             "trajectories": sorted(r["trajectory_id"] for r in group)}
            for tid, group in sorted(by_task.items())]


def label_stats(rows: list[dict]) -> list[dict]:
    n = len(rows)
    c = Counter(r["audit_label"] for r in rows)
    return [{"audit_label": l, "count": c[l], "share": round(c[l] / n, 4)} for l in AUDIT_LABELS]


def run_block1() -> dict:
    rules = load_yaml(CONFIG / "audit_rules.yaml")
    trajs = read_jsonl(CALIBRATION / "retail_60_trajectories.jsonl")
    tasks = load_tasks()
    rows = label_trajectories(trajs, tasks, rules)
    rows, adj, kappa = adjudicate(rows, read_csv(CALIBRATION / "peer_audit_6.csv"))
    excl = exclusions(rows)
    write_csv(REPORTS / "audit_60_trajectories.csv", rows, AUDIT_COLUMNS)
    write_csv(REPORTS / "audit_label_stats.csv", label_stats(rows), ["audit_label", "count", "share"])
    write_csv(REPORTS / "audit_adjudication.csv", adj,
              ["trajectory_id", "primary_label", "peer_label", "final_label", "rule"])
    write_json(REPORTS / "audit_exclusions.json", {"cohen_kappa_double_audit": round(kappa, 4), "exclusions": excl})
    dev = read_json_ids(SLICES / "retail_dev_task_ids.json")
    excluded = {e["id"] for e in excl}
    write_json(SLICES / "retail_dev_clean_task_ids.json",
               {"slice": "retail_dev_clean", "benchmark": "tau2-bench-retail", "derived_from": "retail_dev_task_ids.json",
                "excluded": sorted(excluded), "task_ids": [t for t in dev if t not in excluded]})
    return {"rows": rows, "kappa": kappa, "exclusions": excl}


def read_json_ids(path) -> list[str]:
    import json
    data = json.loads(path.read_text())
    return data["task_ids"] if isinstance(data, dict) else data
