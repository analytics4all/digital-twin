from unittest import TestCase
from unittest.mock import patch
from prepare_role import plan, apply


class RolePlanTests(TestCase):
    def test_exact_subject_and_model(self):
        spec = plan("123456789012", "us-east-1", "dev")
        statement = spec["trust"]["Statement"][0]
        self.assertEqual(statement["Condition"]["StringEquals"], {
            "token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
            "token.actions.githubusercontent.com:sub":"repo:analytics4all/digital-twin:environment:evaluation-dev",
        })
        self.assertEqual(spec["policy"]["Statement"], [{
            "Effect":"Allow","Action":"bedrock:InvokeModel",
            "Resource":"arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0",
            "Condition":{"StringEquals":{"aws:RequestedRegion":"us-east-1"}},
        }])
        self.assertEqual(spec["maximum_session_seconds"],7200)

    def test_reject_wildcard_account_region_environment(self):
        for args in [("*","us-east-1","dev"),("123456789012","*","dev"),
                     ("123456789012","us-east-1","*"),("123456789012","us-gov-west-1","dev")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                plan(*args)

    def test_wrong_account_stops_before_any_creation(self):
        with patch("prepare_role.aws", return_value={"Account":"999999999999"}) as mock:
            with self.assertRaises(RuntimeError):
                apply(plan("123456789012","us-east-1","dev"))
            mock.assert_called_once_with("sts","get-caller-identity")

    def test_existing_provider_requires_expected_audience(self):
        with patch("prepare_role.aws", side_effect=[
            {"Account":"123456789012"},
            {"Url":"token.actions.githubusercontent.com","ClientIDList":["other"]},
        ]) as mock:
            with self.assertRaises(RuntimeError):
                apply(plan("123456789012","us-east-1","dev"))
            self.assertEqual(mock.call_count,2)

    def test_benchmark_only_deployment_guard(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/deploy.yml").read_text()
        self.assertRegex(workflow, r"(?m)^      deploy_after_evaluation:\n[^\n]*\n        required: true\n        default: false\n        type: boolean")
        self.assertIn("if: inputs.deploy_after_evaluation == true && needs.evaluate.result == 'success' && needs.evaluate.outputs.approved == 'true'", workflow)
