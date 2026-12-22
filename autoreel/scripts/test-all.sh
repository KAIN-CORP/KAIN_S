#!/usr/bin/env bash
# Run every test suite plus the dashboard build (Linux/macOS/Git Bash).
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

if [ -x ".venv/bin/python" ]; then
  python=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  python="$root/.venv/Scripts/python.exe"
else
  python="python"
fi

echo "== root: shared + orchestrator =="
"$python" -m pytest

for service in creator tester gatherer publisher analytics; do
  echo "== $service =="
  (cd "$service" && "$python" -m pytest -q)
done

if [ -d dashboard/node_modules ]; then
  echo "== dashboard build =="
  (cd dashboard && npm run build)
fi

echo "All suites passed."
