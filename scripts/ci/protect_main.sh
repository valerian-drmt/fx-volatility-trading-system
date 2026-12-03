#!/bin/sh
# Apply the branch protection rule of main from its file (audit 08, OPS-03).
# Run from the repo root by the repo owner: sh scripts/ci/protect_main.sh
set -eu
gh api -X PUT "repos/{owner}/{repo}/branches/main/protection" \
  --input infrastructure/github/main-protection.json \
  --jq '"required checks: \(.required_status_checks.contexts | length), admins included: \(.enforce_admins.enabled)"'
