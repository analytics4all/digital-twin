"""Plan or create a dedicated GitHub OIDC role. No invocation or deployment.

Run from an authorized AWS CLI/CloudShell session. Default mode only prints
the proposed policies. --apply creates a NEW role; existing roles are not
modified. Supported scope: direct Amazon Nova Micro foundation-model invocation.
"""
import argparse
import json
import re
import subprocess

MODEL = "amazon.nova-micro-v1:0"
REPOSITORY = "analytics4all/digital-twin"


def plan(account, region, environment):
    if not re.fullmatch(r"[0-9]{12}", account):
        raise ValueError("Expected a 12-digit AWS account ID")
    if (not re.fullmatch(r"(?:us|eu|ap|ca|sa|me|af|il|mx)-[a-z]+(?:-[a-z]+)*-[0-9]+", region)
            or region.startswith(("us-gov-", "us-iso", "us-isob", "us-isof"))):
        raise ValueError("Use a commercial AWS region, not GovCloud or China")
    if environment not in {"dev", "test", "prod"}:
        raise ValueError("Unknown evaluation target")
    name = f"digital-twin-evaluation-{environment}"
    provider = f"arn:aws:iam::{account}:oidc-provider/token.actions.githubusercontent.com"
    subject = f"repo:{REPOSITORY}:environment:evaluation-{environment}"
    trust = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Federated": provider},
            "Action": "sts:AssumeRoleWithWebIdentity",
            "Condition": {"StringEquals": {
                "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                "token.actions.githubusercontent.com:sub": subject,
            }},
        }],
    }
    policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Action": "bedrock:InvokeModel",
            "Resource": f"arn:aws:bedrock:{region}::foundation-model/{MODEL}",
            "Condition": {"StringEquals": {"aws:RequestedRegion": region}},
        }],
    }
    return {"account": account, "region": region, "environment": f"evaluation-{environment}",
            "role_name": name, "role_arn": f"arn:aws:iam::{account}:role/{name}",
            "oidc_provider": provider, "model": MODEL, "trust": trust,
            "policy": policy, "maximum_session_seconds": 7200}


def aws(*args):
    completed = subprocess.run(["aws", *args, "--output", "json", "--no-cli-pager"],
                               check=True, capture_output=True, text=True)
    return json.loads(completed.stdout) if completed.stdout.strip() else {}


def apply(spec):
    identity = aws("sts", "get-caller-identity")
    if identity.get("Account") != spec["account"]:
        raise RuntimeError("Active AWS account differs from explicitly selected account")
    provider = aws("iam", "get-open-id-connect-provider", "--open-id-connect-provider-arn",
                   spec["oidc_provider"])
    if ("sts.amazonaws.com" not in provider.get("ClientIDList", []) or
            provider.get("Url", "").removeprefix("https://") != "token.actions.githubusercontent.com"):
        raise RuntimeError("Existing GitHub OIDC provider is missing or misconfigured")
    # Create-role rejects an existing role. Never change unrelated privileges.
    created = aws("iam", "create-role", "--role-name", spec["role_name"],
                  "--description", "Isolated Digital Twin benchmark invocation only",
                  "--max-session-duration", str(spec["maximum_session_seconds"]),
                  "--assume-role-policy-document", json.dumps(spec["trust"]))
    if created.get("Role", {}).get("Arn") != spec["role_arn"]:
        raise RuntimeError("Role ARN does not match the reviewed plan")
    aws("iam", "put-role-policy", "--role-name", spec["role_name"],
        "--policy-name", "InvokeOnlyNovaMicro", "--policy-document", json.dumps(spec["policy"]))
    # Verify identity, exact inline policy and absence of attached managed policies.
    role = aws("iam", "get-role", "--role-name", spec["role_name"])["Role"]
    inline = aws("iam", "get-role-policy", "--role-name", spec["role_name"],
                 "--policy-name", "InvokeOnlyNovaMicro")["PolicyDocument"]
    names = aws("iam", "list-role-policies", "--role-name", spec["role_name"])["PolicyNames"]
    attached = aws("iam", "list-attached-role-policies", "--role-name", spec["role_name"])["AttachedPolicies"]
    if (role["Arn"] != spec["role_arn"] or role["AssumeRolePolicyDocument"] != spec["trust"] or
            role["MaxSessionDuration"] != spec["maximum_session_seconds"] or
            inline != spec["policy"] or names != ["InvokeOnlyNovaMicro"] or attached):
        raise RuntimeError("Created role did not match expected least-privilege policy")
    return spec["role_arn"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--environment", choices=["dev","test","prod"], default="dev")
    parser.add_argument("--apply", action="store_true", help="Create the listed NEW role in the selected AWS account")
    parser.add_argument("--confirm-protected-environment", action="store_true",
                        help="Confirm the GitHub environment already exists, requires review, and permits only main")
    args = parser.parse_args()
    if args.apply and not args.confirm_protected_environment:
        parser.error("Create and protect the matching GitHub environment before provisioning the role")
    spec = plan(args.account, args.region, args.environment)
    print(json.dumps(spec, indent=2), flush=True)
    if args.apply:
        try:
            print("Verified role ARN:", apply(spec))
        except (subprocess.CalledProcessError, RuntimeError, KeyError, ValueError):
            raise SystemExit("Role setup failed or could not be verified. Inspect AWS IAM before retrying; "
                             "a new role may exist without an inline policy.") from None


if __name__ == "__main__":
    main()
