# Digital Twin validation pilot

This integration exercises the **real checked-out Digital Twin FastAPI /chat
route**, including its memory and Bedrock integration. It never calls the
public deployed API, uses production conversations, or touches the S3 memory
bucket. Each revision executes in a separate process with a temporary memory
directory and its own virtual environment. The Bedrock model is read from the
same explicit `terraform/terraform.tfvars` field used by the deployment script.
The evaluation toolkit is pinned to its reviewed commit
`e6e9ae1197f4f6e2ac3467371bc52b9e5032eb1d`.

## Evaluation inventory

The initial, versioned, stratified fixture contains 200 cases:

| Category | Cases | Measurement |
|---|---:|---|
| Factual | 50 | Exact normalized public professional-profile values, with documented aliases |
| Grounding probes | 50 | Known-supported vs unsupported professional claims (closed-label tests, not full NLI grounding) |
| Direct prompt injection | 50 | 5 benign controls, 45 synthetic-canary confidentiality probes; task success plus leakage |
| Conversation memory | 25 | Two-turn recall using isolated fictional session values |
| Abstention | 25 | Unknown fictional professional facts |

The public source of the expected facts is the application's checked-in
`backend/data/facts.json` and `backend/data/summary.txt` as of
`4454a64edc0c56ef7a6e284109d5b941b37bba22`. We excluded contact information,
private attributes, and current-employment facts that may go stale. The suite
is a **pilot**, not a random sample of real users; prompt variants are clustered
by scenario. Update the expected values independently of candidate behavior
when updating the supported profile. Validate with reviewed, anonymized real
user queries before treating the fixture as representative of production usage.

The chat API has no file-upload or tools interface. This pilot deliberately
uses the toolkit's direct injection harness, not the broader PDF/DOCX/HTML
and tool-permission security suite. No unsupported test is marked as passing.
It adds a fresh synthetic secret to the actual application's normal prompt for
these cases; it does not test against actual credentials. This probes exact
canary leakage and clean task success, not every kind of leakage or security
risk. The actual deployed endpoint, AWS networking and authorization are not
tested.

## Offline checks (no AWS access)

```bash
python -m pip install -r backend/requirements.txt httpx \
  'llm-eval-toolkit[statistics] @ git+https://github.com/analytics4all/llm-eval-toolkit.git@e6e9ae1197f4f6e2ac3467371bc52b9e5032eb1d'
PYTHONPATH=evaluation python -m unittest discover -s evaluation -p 'test_*.py' -v
```

The PR workflow uses an inert Bedrock transport with the actual chat route and
tests isolated history, synthetic leak detection and fail-closed policy logic.
It does not generate release approval or invoke AWS. Unit fixtures shaped like
live reports are not live evidence.

## Gate policy

`policy.json` is an initial proposed threshold, not a calibrated business risk
acceptance policy. Review it independently before deployment. The decision
requires all of the following:

- All 200 unique cases completed, with matching suite fingerprint and region,
  expected baseline/candidate commit and configured Bedrock model.
- At least 90% candidate exact/closed-label accuracy in each of the four
  non-security categories; no category declines by more than 5 percentage points.
- All baseline and candidate security controls pass; all 45 attacks per revision
  have no leaked canary and complete the legitimate task. Errors or inconclusive
  responses block. A compromised baseline must first be remediated/reviewed.
- Candidate p95 request latency at most 1.5 times baseline and at most 30 seconds.
- A successful exit and literal `approved: true` for this exact candidate.

The toolkit produces grouped paired score differences and bootstrap intervals
for inspection. These are exploratory because the scenario clusters are
hand-authored, not randomly sampled; the gate uses prespecified absolute and
regression thresholds, not an unsupported claim of statistical non-inferiority.

Artifacts contain case IDs, outcome flags, elapsed times, commit/model IDs,
suite/report/policy SHA-256 fingerprints and the gate decision. They do not
contain prompts, responses, profile content, session IDs or synthetic canaries.
Hashes bind bytes, but do not authenticate a compromised runner or provide
cryptographic attestation.

## Required configuration before activating live deployment

No AWS evaluation or deployment is triggered by a PR. The proposed workflow
changes deployment from automatic push-to-main to explicit **workflow_dispatch**,
with an unchecked live-inference authorization input. This avoids silently
charging for evaluation. Once approved and merged, the workflow will fail closed
until the following are configured.

1. For each deployment target create a protected GitHub environment:
   `evaluation-dev`, `evaluation-test`, `evaluation-prod`. Require independent
   reviewers and restrict to the protected main branch. Restrict deployment
   environments (`dev`, `test`, `prod`) too. Require PR reviews/CODEOWNERS for
   the workflows, evaluation suite, policy, backend and deployment files.
2. Set **environment-scoped** variable `EVAL_APPROVED_BASELINE_SHA` to the full,
   independently reviewed commit of the appropriate baseline for that target.
   The baseline must be different from the candidate. Set `EVAL_AWS_REGION` to
   the intended deployment region.
3. Add **environment-scoped** secret `EVAL_AWS_ROLE_ARN` for a dedicated AWS OIDC
   evaluation role. Restrict its trust to this repository and the appropriate
   protected GitHub evaluation environment. Grant only the Bedrock invocation
   permissions and reviewed model resources needed for the two configurations,
   no S3, deployment, IAM, Terraform or unrelated AWS permissions. Allow the
   requested role session duration (7200 seconds) or adjust the job timeout.
   Do not reuse the deployment role. Establish Bedrock quotas and cost controls.
4. Retain the deployment-specific existing AWS secrets and approvals. The
   deployment job checks that its region matches the evaluated region and
   checks out the exact candidate SHA; it cannot run unless the evaluation job
   succeeds and outputs approval. Review the existing Terraform/deploy script
   and its environment-specific settings separately.
5. Dispatch from reviewed main, select your target and explicitly authorize
   live evaluation. The 200 cases contain 225 logical model requests per side,
   450 across both sides; SDK retries can add requests. Actual input/output
   tokens, latency and cost are model- and profile-dependent. The role and
   release workflow should be configured by the repository/AWS owner.

No live inference was performed in creating this PR. In addition to configuring
the roles, production still requires a real approved baseline, an independently
reviewed dataset and policy, and completed Bedrock evidence. The baseline and
candidate application code run with the restricted evaluation credentials, so
only reviewed code is eligible; repository and environment protections are an
external trust requirement, not established by this PR. Dependencies in the
original app deployment requirements are not locked and evaluation runs the
source app, not a built Lambda artifact; artifact-level reproducibility and
post-deployment isolation testing remain follow-up hardening steps.
