"""Run all deterministic local regression checks."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    results = []
    with tempfile.TemporaryDirectory(prefix="avatar2-check-") as temp:
        pytest = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        directory = "services/gateway/tests"
        tracing = f"{directory}/test_tracing.py"
        checks = [
            ("Gateway & AI", [*pytest, directory, "--ignore", tracing, "--basetemp", str(Path(temp) / "gateway")]),
            ("Trace", [*pytest, tracing, "--basetemp", str(Path(temp) / "trace")]),
            ("Offline harness & ablation", [sys.executable, "evals/run_eval.py", "--offline", "--ablation", "--check"]),
            ("Web metrics", ["node", "--test", "web/src/lib/server/trace/metrics.test.ts"]),
            ("Web action card", ["node", "--test", "web/src/lib/utils/action-card-protocol.test.ts"]),
            ("Web trace visuals", ["node", "--test", "web/src/lib/utils/trace-visual.test.ts"]),
            ("Web localization", ["node", "--test", "web/src/lib/utils/i18n-check.test.ts",
                                  "web/src/lib/utils/login-identifier.test.ts"]),
        ]
        environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
        for name, command in checks:
            print(f"\n--- {name} ---", flush=True)
            start = time.monotonic()
            try:
                code = subprocess.run(command, cwd=ROOT, env=environment).returncode
            except OSError as error:
                print(error, file=sys.stderr)
                code = 1
            results.append((name, code, time.monotonic() - start))
    print("\nRegression gate")
    for name, code, elapsed in results:
        print(f"{name}: {'PASS' if code == 0 else 'FAIL'} ({elapsed:.2f}s, exit {code})")
    result = int(any(code for _, code, _ in results))
    print(f"Total: {sum(elapsed for _, _, elapsed in results):.2f}s, exit {result}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
