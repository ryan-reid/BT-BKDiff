"""Runs this repository's checks and prints one line per step, plus the failing lines. Full output goes to log files.

    python scripts/check.py            # every step
    python scripts/check.py NAME ...   # only these: python, node
"""
import glob
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = Path(tempfile.gettempdir()) / f"check-{ROOT.name}"
STEPS = {
    "python": [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
    "node": ["node", "--test", "tests/test_*.cjs"],
}
BAD = re.compile(r"^(FAIL|ERROR)\b|^FAILED|^not ok|\[FAIL\]|: error |^\s*\u2716|^Traceback")


def main(names):
    if unknown := set(names) - set(STEPS):
        raise SystemExit(f"unknown step: {', '.join(unknown)}; there are: {', '.join(STEPS)}")
    LOGS.mkdir(exist_ok=True)
    failed = 0
    for name in names or STEPS:
        command = [f for part in STEPS[name] for f in (sorted(glob.glob(part, root_dir=ROOT)) if "*" in part and part.startswith("tests/") else [part])]
        log, began = LOGS / f"{name}.log", time.time()
        with log.open("wb") as out:
            code = subprocess.run(command, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT).returncode
        print(f"{'FAIL' if code else 'pass'} {name} ({time.time() - began:.0f} s)")
        if code:
            failed += 1
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in [l for l in lines if BAD.search(l)][:15] or lines[-15:]:
                print("    " + line[:200])
            print(f"    full output: {log}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main(sys.argv[1:]))
