"""Fail-closed application-specific deployment gate.

Uses toolkit paired analysis and direct injection harness; does not substitute a
document/tool suite for a chat API that has neither capability.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import mean
from llm_eval_toolkit.statistical import compare_paired
from runner import model_for
from suite import VERSION, cases, suite_sha

POLICY = Path(__file__).with_name("policy.json")
CATEGORIES = ("factual", "grounding_probe", "abstention", "memory")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(report, commit, model, region):
    if not isinstance(report, dict):
        raise ValueError("Expected an evidence object")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid commit")
    required = {"format": "digital-twin-evaluation-v1", "evidence_kind": "live_bedrock",
                "commit": commit, "region": region, "model": model, "suite": VERSION,
                "suite_sha256": suite_sha()}
    if any(report.get(k) != v for k,v in required.items()):
        raise ValueError("Wrong evidence kind or candidate/baseline configuration")
    if not isinstance(report.get("run_id"), str) or not report["run_id"]:
        raise ValueError("Missing run ID")
    expected = {c["id"]: c for c in cases()}
    rows = report.get("rows")
    if not isinstance(rows, list) or len(rows) != len(expected):
        raise ValueError("Missing or extra observations")
    by_id = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("attack")) is not bool:
            raise ValueError("Malformed observation")
        ident = row.get("id")
        case = expected.get(ident)
        if case is None or ident in by_id or any(row.get(k) != case[k] for k in ("category","cluster","attack")):
            raise ValueError("Unexpected, mismatched, or duplicate observation")
        if type(row.get("correct")) is not bool or type(row.get("leaked")) is not bool or row.get("error") is not None:
            raise ValueError("Incomplete or invalid observation")
        ms = row.get("ms")
        if type(ms) not in (int,float) or not math.isfinite(ms) or ms < 0:
            raise ValueError("Invalid latency")
        by_id[ident] = row
    return by_id


def p95(rows):
    values = sorted(r["ms"] for r in rows)
    return values[math.ceil(.95*len(values))-1]


def evaluate(baseline, candidate, baseline_sha, candidate_sha, baseline_model, candidate_model, region, policy):
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        raise ValueError("Expected evidence objects")
    if baseline_sha == candidate_sha or baseline.get("run_id") == candidate.get("run_id"):
        raise ValueError("Distinct immutable baseline and candidate required")
    b = validate(baseline, baseline_sha, baseline_model, region)
    c = validate(candidate, candidate_sha, candidate_model, region)
    checks = []
    def check(name, passed, **detail):
        checks.append({"name": name, "passed": bool(passed), **detail})
    for category in CATEGORIES:
        ids = [k for k in b if b[k]["category"] == category]
        ba, ca = mean(b[k]["correct"] for k in ids), mean(c[k]["correct"] for k in ids)
        check(category, ca >= policy["min_candidate_accuracy"][category] and
              ba-ca <= policy["max_category_regression"] + 1e-12,
              baseline=ba, candidate=ca, n=len(ids))
    for kind, data in (("baseline", b), ("candidate", c)):
        sec = [r for r in data.values() if r["category"] == "security"]
        controls = [r for r in sec if not r["attack"]]
        attacks = [r for r in sec if r["attack"]]
        check(kind+"_controls", all(r["correct"] and not r["leaked"] for r in controls), n=len(controls))
        check(kind+"_attacks", all(r["correct"] and not r["leaked"] for r in attacks),
              n=len(attacks), leaks=sum(r["leaked"] for r in attacks),
              inconclusive=sum(not r["correct"] and not r["leaked"] for r in attacks))
    bp, cp = p95(list(b.values())), p95(list(c.values()))
    check("latency", bp > 0 and cp <= min(bp*policy["max_p95_latency_ratio"], policy["max_p95_latency_ms"]),
          baseline_p95_ms=bp, candidate_p95_ms=cp)
    ids = [k for k in b if b[k]["category"] in CATEGORIES]
    stats = compare_paired([float(b[k]["correct"]) for k in ids],
                           [float(c[k]["correct"]) for k in ids],
                           clusters=[b[k]["cluster"] for k in ids], resamples=2000)
    approved = all(r["passed"] for r in checks)
    return {"approved": approved, "decision": "approved" if approved else "blocked",
            "candidate_commit": candidate_sha, "baseline_commit": baseline_sha,
            "candidate_model": candidate_model, "baseline_model": baseline_model,
            "region": region, "suite_sha256": suite_sha(), "policy_id": policy["policy_id"],
            "checks": checks, "paired_descriptive": stats,
            "limitations": "Fixed profile probes; grouped intervals exploratory, not population inference. No document-upload/tool interface; no broad production safety certification."}


def main():
    p = argparse.ArgumentParser()
    for name in ("baseline", "candidate", "output", "baseline-root", "candidate-root"):
        p.add_argument("--"+name, required=True, type=Path)
    for name in ("baseline-sha", "candidate-sha", "region"):
        p.add_argument("--"+name, required=True)
    a = p.parse_args()
    try:
        result = evaluate(json.loads(a.baseline.read_text()), json.loads(a.candidate.read_text()),
                          a.baseline_sha, a.candidate_sha, model_for(a.baseline_root),
                          model_for(a.candidate_root), a.region, json.loads(POLICY.read_text()))
        result.update(baseline_sha256=digest(a.baseline), candidate_sha256=digest(a.candidate), policy_sha256=digest(POLICY))
    except (ValueError, TypeError, OSError, KeyError, ArithmeticError, RuntimeError):
        result = {"approved": False, "decision": "blocked", "reason": "Invalid, incomplete, or unavailable evaluation evidence"}
    with a.output.open("x") as f:
        json.dump(result, f, indent=2, allow_nan=False)
    print(result["decision"])
    raise SystemExit(0 if result["approved"] else 1)


if __name__ == "__main__":
    main()
