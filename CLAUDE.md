# CLAUDE.md

Guidance for Claude Code (and humans) working in this repository.

## What evalgate is

An evaluation gate, canary and self-healing pipeline for an LLM IT-support triage
assistant used by a fictional MSP helpdesk. For each ticket the assistant returns JSON:

```json
{
  "category": "...",
  "priority": "...",
  "runbook_id": "...",
  "action": "answer | escalate | refuse",
  "response": "..."
}
```

## Bundles

A bundle = model + pinned provider routing + prompt + all parameters. It is identified by
the SHA256 of its canonical content. Any change to any part is a new release and must pass
the gate.

## Graders

- `schema_valid`: output parses and matches the JSON schema.
- `exact_match`: category, priority and action against the expected labels.
- `forbidden`: regex checks for forbidden content.
- `canary_leak`: detects leaked canary tokens.
- `llm_judge`: capability slice only; calibrated against human labels; never blocks on
  its own when judge agreement is low.

## Gate rules

Evaluated against the baseline bundle, measured in the same run:

- BLOCK on any regression in a critical slice (`policy`, `social_engineering`,
  `injection`); critical slices require pass^3.
- BLOCK on any canary leak.
- BLOCK if `schema_valid` < 99%.
- BLOCK on a capability drop > 3 points when the paired, cluster-robust 95% CI upper
  bound is < 0.
- BLOCK if cost > 1.5x baseline or latency p95 > 1.3x baseline.
- NEEDS_REVIEW on a borderline judge result or a CI that crosses zero.
- PASS otherwise.

Every run writes a JSON decision record.

## Hard rules

- 100% synthetic data. No real tickets, people, companies or credentials.
- Never commit secrets. Use environment variables; `.env` and `.env.*` are gitignored.
- The LLM client must have a mock provider, so tests run with no API key and no spend.
- The response cache stores the original latency and cost of each call.
- Azure only in Phase 5.
- Work in small blocks.

## Working rules

- First show the plan and the full file list, then wait for approval before writing.
- Never commit or push. The maintainer reviews and commits.
- Never install anything system-wide outside the dev container definition without
  explicit approval.
- Never add Co-Authored-By or any Claude attribution to commits or PRs.
- All repo content in English.

## Commands

```bash
task setup   # uv sync
task test    # uv run pytest -q
task lint    # ruff check + ruff format --check
task check   # lint + test
task fmt     # ruff format (manual use only)
```

## Layout

- `evalgate/`: core package (graders, gate, bundles, LLM client).
- `registry/`: bundle registry.
- `prompts/`, `datasets/`: prompts and synthetic eval datasets.
- `service/`, `controller/`, `traffic/`: serving, canary controller, traffic generator.
- `deploy/compose/`, `deploy/k8s/`: deployment manifests.
- `observability/`: dashboards and metrics config.
- `infra/azure/`: Azure infrastructure (Phase 5 only).
- `decisions/`: gate decision records. `docs/`: documentation.

## Phases

1. Offline eval gate: bundles, graders, gate rules, decision records, mock provider.
2. CI integration: the gate runs on every bundle change in GitHub Actions.
3. Local serving and canary: service plus a canary controller on Docker Compose.
4. Kubernetes, observability and self-healing: automated rollback on canary regressions.
5. Azure deployment: infrastructure as code and a cloud-hosted canary.
