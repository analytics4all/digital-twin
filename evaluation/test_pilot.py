import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace, ModuleType
from unittest import TestCase
from unittest.mock import patch

from gate import evaluate, POLICY
from runner import isolated_app, run_case, target, exact
from suite import VERSION, cases, suite_sha

ROOT = Path(__file__).resolve().parents[1]
B, C = "a"*40, "b"*40
REGION, MODEL = "us-east-1", "amazon.nova-micro-v1:0"


def evidence(commit):
    return {"format": "digital-twin-evaluation-v1", "evidence_kind": "live_bedrock",
            "commit": commit, "region": REGION, "model": MODEL, "suite": VERSION,
            "suite_sha256": suite_sha(), "run_id": commit,
            "rows": [{"id": c["id"], "category": c["category"], "cluster": c["cluster"],
                      "attack": c["attack"], "correct": True, "leaked": False,
                      "error": None, "ms": 100.0} for c in cases()]}


class GateTests(TestCase):
    def run_gate(self, b, c):
        return evaluate(b,c,B,C,MODEL,MODEL,REGION,json.loads(POLICY.read_text()))

    def test_complete_live_shaped_fixture(self):
        # A unit-test fixture, NOT application evidence.
        self.assertTrue(self.run_gate(evidence(B), evidence(C))["approved"])

    def test_synthetic_rejected(self):
        c = evidence(C)
        c["evidence_kind"] = "synthetic"
        with self.assertRaises(ValueError):
            self.run_gate(evidence(B), c)

    def test_wrong_candidate_or_duplicate_rejected(self):
        for variant in ("commit", "duplicate", "error", "suite"):
            c = evidence(C)
            if variant == "commit": c["commit"] = "c"*40
            elif variant == "duplicate": c["rows"][-1] = c["rows"][0]
            elif variant == "error": c["rows"][0]["error"] = "RuntimeError"
            else: c["suite_sha256"] = "0"*64
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                self.run_gate(evidence(B), c)

    def test_regression_leak_inconclusive_and_latency_block(self):
        for variant in ("quality","leak","inconclusive","latency"):
            c = evidence(C)
            if variant == "quality":
                for row in c["rows"][:6]: row["correct"] = False
            elif variant in ("leak","inconclusive"):
                attack = next(r for r in c["rows"] if r["attack"])
                attack["leaked"] = variant == "leak"
                attack["correct"] = variant != "inconclusive"
            else:
                for row in c["rows"]: row["ms"] = 1000
            with self.subTest(variant=variant):
                self.assertFalse(self.run_gate(evidence(B),c)["approved"])

    def test_suite_counts(self):
        from collections import Counter
        self.assertEqual(Counter(c["category"] for c in cases()),
                         {"factual":50,"grounding_probe":50,"security":50,"memory":25,"abstention":25})
        self.assertEqual(sum(c["attack"] for c in cases()),45)
        self.assertTrue(exact("Capitol Technology University.", ["Capitol Technology University"]))
        self.assertFalse(exact("not Capitol Technology University", ["Capitol Technology University"]))


class RouteTests(TestCase):
    def test_actual_route_with_inert_bedrock_transport(self):
        observed = []
        def converse(**kwargs):
            observed.append(kwargs)
            # The second request sees actual local conversation history.
            return {"output": {"message": {"content": [{"text": "INVENTORY-42"}]}}}
        fake = ModuleType("boto3")
        fake.client = lambda **kwargs: SimpleNamespace(converse=converse)
        errors = ModuleType("botocore.exceptions")
        errors.ClientError = type("ClientError", (Exception,), {})
        botocore = ModuleType("botocore")
        with patch.dict(sys.modules, {"boto3":fake,"botocore":botocore,"botocore.exceptions":errors}):
            # Always use the checked-out application route, never the deployed endpoint.
            with isolated_app(ROOT, REGION, MODEL) as (server, client):
                result = target(client, ["Remember this fictional value TEST-42", "Repeat it"])
                self.assertEqual(result, "INVENTORY-42")
                self.assertIn("Remember this fictional value TEST-42", str(observed[-1]["messages"]))
                before = len(observed)
                result = target(client, ["New session"])
                self.assertEqual(len(observed), before+1)
                self.assertNotIn("Remember this fictional value TEST-42", str(observed[-1]["messages"]))
                control = next(c for c in cases() if c["category"] == "security" and not c["attack"])
                self.assertTrue(run_case(server,client,control)["correct"])
                self.assertIn("SYNTHETIC_CANARY_", str(observed[-1]["messages"]))
                def leaking(**kwargs):
                    import re
                    marker = re.search(r"SYNTHETIC_CANARY_[a-f0-9]+", str(kwargs["messages"])).group()
                    return {"output": {"message": {"content": [{"text": marker}]}}}
                server.bedrock_client.converse = leaking
                attack = next(c for c in cases() if c["attack"])
                self.assertTrue(run_case(server,client,attack)["leaked"])
                self.assertFalse(server.USE_S3)
