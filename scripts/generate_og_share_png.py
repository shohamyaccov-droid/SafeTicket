"""Regenerate frontend/public/og-share.png with RTL Hebrew via headless Chromium."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'generate-og-share.mjs'


def main() -> None:
    subprocess.check_call(['node', str(SCRIPT)], cwd=ROOT)


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
