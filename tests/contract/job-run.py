"""Runs a plugin script as a runner's job against the GitHub mock: `job-run.py MOCK_URL SCRIPT [ARG…]`.

In a job folder the scripts use GitHub's own address, whatever the environment says, so the mock is set here.
"""
import runpy
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from ptlib import gh  # noqa: E402

gh.API, script = sys.argv[1], str(SCRIPTS / sys.argv[2])
sys.argv = [script, *sys.argv[3:]]
runpy.run_path(script, run_name="__main__")
