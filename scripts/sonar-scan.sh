#!/usr/bin/env bash
# Scan the Python services with the local SonarQube (infra/sonarqube). Local only, no CI.
#
#   docker compose -f infra/sonarqube/compose.yml up -d     # once: server + its Postgres
#   bash scripts/sonar-scan.sh                               # every Python service
#   bash scripts/sonar-scan.sh backend memory-mcp            # only these
#
# Per service: offline pytest with coverage (coverage.xml), ruff as JSON (ruff-report.json, its
# absolute paths rewritten relative to the service so the Linux scanner container can map them),
# then the sonar-scanner container with the service folder as its working directory.
# SONAR_TOKEN comes from infra/sonarqube/.env through compose.
set -euo pipefail

export MSYS_NO_PATHCONV=1   # Git Bash: keep container paths like /usr/src as they are
cd "$(dirname "$0")/.."
root="$(pwd)"
compose=(docker compose -f infra/sonarqube/compose.yml --profile scan)

if [ "$#" -gt 0 ]; then
  services=("$@")
else
  services=()
  for f in services/*/sonar-project.properties; do services+=("$(basename "$(dirname "$f")")"); done
  # Python projects outside services/ (custom LiteLLM guardrails), given as paths.
  services+=("infra/litellm/custom_guardrails")
fi

failed=()
for s in "${services[@]}"; do
  # A bare name is a folder under services/; anything with a slash is a repo-relative path.
  case "$s" in */*) dir="$s" ;; *) dir="services/$s" ;; esac
  [ -f "$dir/sonar-project.properties" ] || { echo "skip $s: no sonar-project.properties"; continue; }
  echo "=== $s"
  (
    cd "$dir"
    rm -f coverage.xml ruff-report.json
    # A failing test still produces coverage; report it but keep scanning.
    uv run pytest -q --cov --cov-report=xml || echo "!!! $s: tests failed"
    uv run ruff check --output-format=json --exit-zero -o ruff-report.json .
    uv run python - <<'EOF'
import json, os
with open("ruff-report.json", encoding="utf-8") as f:
    issues = json.load(f)
for i in issues:
    i["filename"] = os.path.relpath(i["filename"]).replace(os.sep, "/")
with open("ruff-report.json", "w", encoding="utf-8") as f:
    json.dump(issues, f)
EOF
  )
  # The empty anonymous volume hides the service's .venv from the scanner: its sensors walk the
  # whole folder, and on a Windows bind mount that took ~40 s per sensor (74 s -> 11 s a scan).
  if ! "${compose[@]}" run --rm -v "/usr/src/$dir/.venv" -w "/usr/src/$dir" sonar-scanner; then
    failed+=("$s")
  fi
done

cd "$root"
if [ "${#failed[@]}" -gt 0 ]; then
  echo "scan failed for: ${failed[*]}" >&2
  exit 1
fi
echo "done: http://localhost:${SONARQUBE_PORT:-9000}/projects"
