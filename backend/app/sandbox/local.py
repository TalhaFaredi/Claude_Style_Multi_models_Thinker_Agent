"""Local restricted executor for short math programs (local-first stand-in for the spec 08 section 4 sandbox).

What it is: model-written Python that only computes (math, fractions, sympy, numpy, itertools ...) is checked
statically and then run in a separate interpreter process with a timeout and an output cap.

What it is NOT: an isolation boundary like gVisor or a Firecracker microVM. It refuses file, network, process,
introspection and dynamic-code features by an import allow-list and a name/attribute deny-list, which is
enough for verifier programs and program-of-thought math, and it is why arbitrary user code (exec_code)
only runs in the Docker sandbox. Production must use a real sandbox adapter (SANDBOX_PROVIDER).
"""
from __future__ import annotations

import ast
import asyncio
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass

ALLOWED_MODULES = {
    "math", "cmath", "fractions", "decimal", "itertools", "functools", "collections", "statistics", "heapq", "bisect",
    "string", "operator", "random", "re", "typing", "dataclasses", "numbers", "sympy", "numpy", "mpmath",
}
# Names and attributes that reach files, processes, the network, dynamic code or interpreter internals.
DENIED = {
    "open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "vars", "getattr", "setattr", "delattr",
    "breakpoint", "exit", "quit", "help", "memoryview", "classmethod", "staticmethod", "super", "object",
    "sympify", "parse_expr", "lambdify", "S", "preview", "evaluate", "srepr", "init_printing", "codegen", "autowrap",
    "ufuncify", "utilities", "printing", "parsing", "load", "save", "savez", "savez_compressed", "savetxt", "loadtxt",
    "fromfile", "tofile", "genfromtxt", "memmap", "DataSource", "ctypeslib", "f2py", "distutils", "testing", "lib",
    "system", "popen", "spawn", "fork", "sys", "os", "subprocess", "builtins", "modules", "import_module", "loader",
    "read", "write", "pickle", "marshal", "shelve", "socket", "urllib", "http", "requests", "ctypes", "threading",
    "multiprocessing", "asyncio", "signal", "resource", "pathlib", "shutil", "glob", "tempfile", "io", "gc", "inspect",
}
MAX_CODE_BYTES = 20_000
MAX_OUTPUT = 16_000


class Rejected(ValueError):
    """The program uses something outside the allow-list."""


def check(code: str) -> None:
    """Static check. Raises Rejected with the first problem found."""
    if not code.strip() or len(code.encode("utf-8")) > MAX_CODE_BYTES:
        raise Rejected("program must be 1 to 20,000 bytes")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise Rejected(f"syntax error: {e.msg} (line {e.lineno})") from e
    def module_ok(name: str | None) -> bool:
        parts = (name or "").split(".")
        return parts[0] in ALLOWED_MODULES and not any(p in DENIED or p.startswith("_") for p in parts[1:])

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not module_ok(alias.name):
                    raise Rejected(f"import not allowed: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level or not module_ok(node.module):
                raise Rejected(f"import not allowed: {node.module}")
            for alias in node.names:
                if alias.name == "*" or alias.name in DENIED or alias.name.startswith("_"):
                    raise Rejected(f"import not allowed: {alias.name}")
        elif isinstance(node, ast.Name) and (node.id in DENIED or node.id.startswith("__")):
            raise Rejected(f"name not allowed: {node.id}")
        elif isinstance(node, ast.Attribute) and (node.attr in DENIED or node.attr.startswith("_")):
            raise Rejected(f"attribute not allowed: {node.attr}")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.Await)):
            raise Rejected(f"statement not allowed: {type(node).__name__}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value:
            raise Rejected("strings with double underscores are not allowed")


@dataclass
class ExecResult:
    ok: bool
    stdout: str
    error: str = ""
    seconds: float = 0.0


def _hidden() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


async def run_python(code: str, *, timeout_s: float = 20.0) -> ExecResult:
    """Check, then run in a fresh isolated interpreter (-I: no env vars, no user site, no cwd on sys.path)."""
    try:
        check(code)
    except Rejected as e:
        return ExecResult(False, "", f"rejected: {e}")
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="hive-exec-") as work:
        env = {"PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0", "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
               "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
        proc = await asyncio.create_subprocess_exec(sys.executable, "-I", "-", cwd=work, env=env, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, **_hidden())
        try:
            out, err = await asyncio.wait_for(proc.communicate(code.encode("utf-8")), timeout=timeout_s)
        except (TimeoutError, asyncio.TimeoutError):
            proc.kill()
            await proc.wait()
            return ExecResult(False, "", f"time limit of {timeout_s:.0f} s reached", time.perf_counter() - t0)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
    stdout = out.decode("utf-8", "replace")[:MAX_OUTPUT]
    stderr = err.decode("utf-8", "replace")[-2000:]
    ok = proc.returncode == 0
    return ExecResult(ok, stdout, "" if ok else (stderr.strip().splitlines() or ["exit status " + str(proc.returncode)])[-1],
                      time.perf_counter() - t0)
