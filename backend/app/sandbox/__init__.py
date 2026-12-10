"""Code execution adapters (spec 08 section 4).

Local-first: `local_restricted` runs checked math programs on this machine (see local.py for its limits).
The Docker adapter (app/tools/code_runner.py) is used for arbitrary code when Docker is installed.
E2B and Daytona adapters are later phases; `SANDBOX_PROVIDER` selects among what exists.
"""
from app.sandbox.local import ExecResult, Rejected, check, run_python

__all__ = ["ExecResult", "Rejected", "check", "run_python"]
