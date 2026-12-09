#!/usr/bin/env python3
"""Post-process pipeline: validate -> plan -> deterministic fixes -> revalidate.

Runs the Blender-headless fixers (scripts/normalize_asset.py, scripts/remesh.py)
guided by the validator's `fix_plan`, up to --iterations times (default 2).
Everything that stays red after the loop is reported for a human.

Usage:
    python3 scripts/postprocess.py in.glb out.glb
    python3 scripts/postprocess.py in.glb out.glb --target-height 0.8 --json report.json
    python3 scripts/postprocess.py in.glb out.glb --blender /Applications/Blender.app/Contents/MacOS/Blender

Exit code: 0 when the final validation has no errors, 1 otherwise, 2 on tooling
failure (Blender missing, script crashed).
Final machine-readable report is printed as `POSTPROCESS_RESULT <json>`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VALIDATE = REPO / "scripts" / "validate_asset.py"
NORMALIZE = REPO / "scripts" / "normalize_asset.py"
REMESH = REPO / "scripts" / "remesh.py"

BLENDER_CANDIDATES = (
    "blender",
    "/Applications/Blender.app/Contents/MacOS/Blender",
    shutil.which("blender") or "",
)


def _windows_blender() -> str | None:
    """Blender installed via the MSI on Windows is usually not on PATH."""
    if os.name != "nt":
        return None
    roots = (
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    )
    installs: list[Path] = []
    for root in roots:
        installs += Path(root).glob(r"Blender Foundation\Blender *\blender.exe")
    if not installs:
        return None

    def version_key(path: Path):
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.parent.name)]

    return str(max(installs, key=version_key))


class ToolError(RuntimeError):
    pass


def find_blender(explicit: str | None = None) -> str:
    if explicit:
        if Path(explicit).exists():
            return explicit
        raise ToolError(f"blender not found at {explicit}")
    for cand in BLENDER_CANDIDATES:
        if cand and Path(cand).exists():
            return cand
        found = shutil.which(cand) if cand else None
        if found:
            return found
    from_windows = _windows_blender()
    if from_windows:
        return from_windows
    raise ToolError("blender not found; pass --blender or add it to PATH")


def marker_json(stdout: str, marker: str) -> dict:
    """Extract the last `MARKER {json}` line from a Blender script's stdout."""
    payload = None
    for line in stdout.splitlines():
        if line.startswith(marker + " "):
            payload = line[len(marker) + 1:]
    if payload is None:
        raise ToolError(f"no {marker} line in output; tail: {stdout.strip()[-400:]}")
    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ToolError(f"bad {marker} json: {exc}") from exc


def validate(blender: str, path: Path, extra: list[str]) -> dict:
    proc = subprocess.run(
        [blender, "-b", "-P", str(VALIDATE), "--", str(path)] + extra + ["--quiet"],
        capture_output=True, text=True, timeout=300,
    )
    try:
        return marker_json(proc.stdout, "VALIDATION_RESULT")
    except ToolError:
        if proc.returncode == 2 or "VALIDATION_ERROR" in proc.stdout:
            tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
            raise ToolError("validator failed: " + " | ".join(tail)) from None
        raise


def build_plan(report: dict) -> tuple[list[str], bool]:
    """Return (steps to run, unwrap requested). The unwrap step has no script of
    its own: normalize performs it, and remesh always re-unwraps anyway."""
    steps = [item["step"] for item in report.get("fix_plan", [])]
    unwrap = "unwrap" in steps
    if unwrap:
        steps = [s for s in steps if s != "unwrap"]
        if not steps:
            steps = ["normalize"]
    seen, plan = set(), []
    for s in steps:
        if s not in seen:
            seen.add(s)
            plan.append(s)
    return plan, unwrap

def run_step(blender: str, step: str, src: Path, dst: Path, opts: argparse.Namespace,
             unwrap: bool) -> dict:
    if step == "normalize":
        cmd = [blender, "-b", "-P", str(NORMALIZE), "--", str(src), str(dst),
               "--weld-dist", "1e-4"]
        if opts.target_height:
            cmd += ["--target-height", str(opts.target_height)]
        if unwrap:
            cmd += ["--force-unwrap"]
        marker = "NORMALIZE_RESULT"
    elif step == "remesh":
        faces = opts.faces or max(opts.max_tris // 3, 2000)
        cmd = [blender, "-b", "-P", str(REMESH), "--", str(src), str(dst),
               "--faces", str(faces), "--unwrap"]
        marker = "REMESH_RESULT"
    else:
        raise ToolError(f"unknown step: {step}")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1200)
    result = marker_json(proc.stdout, marker)
    if not dst.exists():
        raise ToolError(f"step {step} produced no output file")
    return result


def postprocess(args: argparse.Namespace) -> dict:
    started = time.time()
    blender = find_blender(args.blender)
    src = Path(args.input).resolve()
    dst = Path(args.output).resolve()
    if not src.is_file():
        raise ToolError(f"input not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    workdir = dst.parent / f".postprocess_{dst.stem}"
    workdir.mkdir(exist_ok=True)
    current = src
    steps_run: list[dict] = []
    first = validate(blender, current, args.validator_extra)
    report = first
    plan, unwrap = build_plan(report)

    for iteration in range(1, args.iterations + 1):
        if not plan:
            break
        for i, step in enumerate(plan):
            out = workdir / f"it{iteration}_{i}_{step}.glb"
            detail = run_step(blender, step, current, out, args, unwrap)
            current = out
            steps_run.append({"iteration": iteration, "step": step,
                             "seconds": detail.get("seconds"),
                             "actions": detail.get("actions") or detail.get("method")})
        report = validate(blender, current, args.validator_extra)
        plan, unwrap = build_plan(report)
        if not plan:
            break

    if current != dst:
        shutil.copyfile(current, dst)
    final = report
    remaining = [
        {"id": c["id"], "status": c["status"], "fix": c["fix"], "fix_mode": c["fix_mode"]}
        for c in final["checks"] if c["status"] != "ok"
    ]
    fixed = sorted(
        {c["id"] for c in first["checks"] if c["status"] != "ok"}
        - {c["id"] for c in final["checks"] if c["status"] != "ok"}
    )
    result = {
        "input": str(src),
        "output": str(dst),
        "seconds": round(time.time() - started, 1),
        "iterations": len({s["iteration"] for s in steps_run}),
        "steps": steps_run,
        "fixed": fixed,
        "remaining": remaining,
        "final_ok": final["ok"],
        "final_errors": final["errors"],
        "final_warnings": final["warnings"],
    }
    shutil.rmtree(workdir, ignore_errors=True)
    return result


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="validate -> plan -> fix -> revalidate")
    p.add_argument("input")
    p.add_argument("output")
    p.add_argument("--target-height", type=float, default=None, help="metres")
    p.add_argument("--max-tris", type=int, default=100_000)
    p.add_argument("--faces", type=int, default=None, help="quad target for remesh step")
    p.add_argument("--iterations", type=int, default=2, choices=range(1, 4))
    p.add_argument("--blender", default=None)
    p.add_argument("--json", dest="json_path", default=None)
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args(argv)
    args.validator_extra = ["--max-tris", str(args.max_tris)]
    if args.target_height:
        args.validator_extra += ["--target-height", str(args.target_height)]
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        result = postprocess(args)
    except ToolError as exc:
        print(f"POSTPROCESS_ERROR {exc}", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        print("POSTPROCESS_ERROR blender step timed out", file=sys.stderr)
        return 2
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if not args.quiet:
        print(f"{'PASS' if result['final_ok'] else 'FAIL'} {result['output']} "
              f"({result['seconds']}s, {result['iterations']} iteration(s))")
        if result["fixed"]:
            print("  fixed: " + ", ".join(result["fixed"]))
        for item in result["remaining"]:
            print(f"  [{item['status']}/{item['fix_mode']}] {item['id']}: {item['fix']}")
    print("POSTPROCESS_RESULT " + json.dumps(result, ensure_ascii=False))
    return 0 if result["final_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
