#!/usr/bin/env python3
"""Install the local Hunyuan3D-2 mini pipeline into an existing ComfyUI.

Usage:
    python install.py                          # install (ComfyUI default: ~/ComfyUI)
    python install.py --comfyui /path/to/ComfyUI
    python install.py --check                  # verify an existing installation, change nothing

Works the same on macOS, Linux and Windows; standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WRAPPER_REPO = "https://github.com/kijai/ComfyUI-Hunyuan3DWrapper"
WRAPPER_COMMIT = "2609efa38f6a98292476f714839b7c1e5f9b699a"
PATCH = HERE / "patches" / "hunyuan3d-mini-latents.patch"
MODELS_JSON = HERE / "models.json"
WORKFLOW = "Hy3D_Unified.json"

# ---------- output ----------

_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, msg: str) -> str:
    return f"\033[{code}m{msg}\033[0m" if _COLOR else msg


def say(msg: str) -> None:
    print("\n" + _c("1;36", f"== {msg}"))


def warn(msg: str) -> None:
    print(_c("1;33", f"!! {msg}"))


def ok(msg: str) -> None:
    print(_c("1;32", f"   ok: {msg}"))


def die(msg: str) -> None:
    print(_c("1;31", f"ERROR: {msg}"), file=sys.stderr)
    raise SystemExit(1)


def _enable_ansi() -> None:
    """Enable VT processing so ANSI colors work in cmd/PowerShell on Windows."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VTP
    except Exception:
        pass


# ---------- helpers ----------


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, **kw)


def git(wrapper: Path, *args: str, **kw) -> subprocess.CompletedProcess:
    return run(["git", "-C", str(wrapper), *args], **kw)


def _probe(py: str) -> str | None:
    """Version string if this python actually runs, else None.

    Guards against Windows Store stubs (python3.exe aliases) that exist
    but do not execute.
    """
    try:
        proc = run([py, "-c", "import sys; print(sys.version.split()[0])"],
                   capture_output=True, text=True, timeout=60)
    except OSError:
        return None
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    return None


def find_comfy_python(comfy: Path) -> tuple[str, str] | None:
    """(python, version) inside a ComfyUI install: venv, .venv or python_embeded."""
    candidates = [
        comfy / "venv" / "bin" / "python",
        comfy / "venv" / "Scripts" / "python.exe",
        comfy / ".venv" / "bin" / "python",
        comfy / ".venv" / "Scripts" / "python.exe",
        comfy / "python_embeded" / "python.exe",
    ]
    if os.name == "nt":
        candidates += [Path(shutil.which("python") or ""), Path(shutil.which("python3") or "")]
    else:
        candidates += [Path(shutil.which("python3") or ""), Path(shutil.which("python") or "")]
    for cand in candidates:
        if not str(cand) or not cand.exists():
            continue
        version = _probe(str(cand))
        if version:
            return str(cand), version
    return None


def human(nbytes: float) -> str:
    return f"{nbytes / 1e9:.1f}G" if nbytes >= 1e9 else f"{nbytes / 1e6:.0f}M"


def download(url: str, target: Path, label: str, total_hint: int = 0) -> None:
    """Download with resume (.part file), 416 self-heal and a progress line."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    start = part.stat().st_size if part.exists() else 0
    try:
        req = urllib.request.Request(url, headers={"Range": f"bytes={start}-"} if start else {})
        resp = urllib.request.urlopen(req)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and start:  # stale .part larger than the file: start over
            part.unlink(missing_ok=True)
            start = 0
            try:
                resp = urllib.request.urlopen(urllib.request.Request(url))
            except Exception as exc2:
                print()
                raise SystemExit(f"ERROR: download failed ({label}): {exc2}") from exc2
        else:
            print()
            raise SystemExit(f"ERROR: download failed ({label}): HTTP {exc.code}") from exc
    except Exception as exc:
        print()
        raise SystemExit(f"ERROR: download failed ({label}): {exc}") from exc
    total = start + total_hint
    done = start
    last_print = 0.0
    try:
        with resp:
            if resp.status != 206:  # server ignored Range — restart from zero
                start, done = 0, 0
                if total_hint:
                    total = total_hint
            chunk_len = 1 << 20
            mode = "ab" if start and resp.status == 206 else "wb"
            with open(part, mode) as fh:
                while True:
                    chunk = resp.read(chunk_len)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if done - last_print >= 50e6 or done == total:
                        pct = f" ({done / total:.0%})" if total else ""
                        print(
                            f"   {human(done)} / {human(total) if total else '?'}{pct}",
                            end="\r", flush=True,
                        )
                        last_print = done
    except Exception as exc:
        print()
        raise SystemExit(f"ERROR: download failed ({label}): {exc}") from exc
    print()
    os.replace(part, target)
    ok(f"{label} downloaded")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------- steps ----------


def step_wrapper(custom_nodes: Path, check: bool) -> Path:
    wrapper_dir = custom_nodes / "ComfyUI-Hunyuan3DWrapper"
    say(f"Hunyuan3D wrapper (kijai/ComfyUI-Hunyuan3DWrapper @ {WRAPPER_COMMIT[:7]})")
    if (wrapper_dir / ".git").is_dir():
        cur = git(wrapper_dir, "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
        if cur != WRAPPER_COMMIT:
            warn(f"installed commit is {cur[:7]}, expected {WRAPPER_COMMIT[:7]} (upstream may still work)")
        else:
            ok("commit matches")
    elif wrapper_dir.is_dir():
        warn("directory exists but is not a git checkout; leaving it as is")
    elif check:
        die("wrapper not installed")
    else:
        run(["git", "clone", WRAPPER_REPO, str(wrapper_dir)], check=True)
        git(wrapper_dir, "checkout", WRAPPER_COMMIT, check=True)
    return wrapper_dir


def step_patch(wrapper_dir: Path, check: bool) -> None:
    say("Patch: mini model latent count (512 vs hardcoded 3072)")
    if git(wrapper_dir, "apply", "--reverse", "--check", str(PATCH),
           capture_output=True).returncode == 0:
        ok("already applied")
        return
    if git(wrapper_dir, "apply", "--check", str(PATCH), capture_output=True).returncode == 0:
        if check:
            die("patch not applied (run python install.py)")
        git(wrapper_dir, "apply", str(PATCH), check=True)
        ok("applied")
    else:
        die("patch does not apply — the wrapper checkout differs from the pinned commit")


def step_deps(py: str, wrapper_dir: Path) -> None:
    say("Python dependencies")
    run([py, "-m", "pip", "install", "-q", "-r", str(wrapper_dir / "requirements.txt")], check=True)
    run([py, "-m", "pip", "install", "-q", "rembg", "onnxruntime", "sentencepiece"], check=True)
    ok("wrapper deps + rembg/onnxruntime/sentencepiece")


def step_prep(custom_nodes: Path, check: bool) -> None:
    say("Custom node pack: hy3d-prep")
    prep_dir = custom_nodes / "hy3d-prep"
    if check:
        if (prep_dir / "src" / "nodes.py").is_file():
            ok("installed")
        else:
            warn("missing: run python install.py")
        return
    custom_nodes.mkdir(parents=True, exist_ok=True)
    if prep_dir.exists():
        shutil.rmtree(prep_dir)
    shutil.copytree(
        HERE / "nodes" / "hy3d-prep", prep_dir,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    ok(f"copied to {prep_dir}")


def step_models(comfy: Path, check: bool) -> bool:
    """Install or verify models; True means something is missing/corrupt."""
    say("Models")
    if not MODELS_JSON.is_file():
        warn("models.json missing; skipping")
        return False
    spec = json.loads(MODELS_JSON.read_text(encoding="utf-8"))
    incomplete = False
    for name, entry in spec.items():
        target = comfy / entry["target"]
        label = f"{name} ({human(entry['size_bytes'])})"
        if target.is_file() and target.stat().st_size > 0:
            if sha256_of(target) == entry["sha256"]:
                ok(f"{label} present")
                continue
            warn(f"{label}: checksum mismatch")
            if check:
                incomplete = True
                continue
            warn("re-downloading")
            target.unlink()
        elif check:
            warn(f"{label} missing: {target}")
            incomplete = True
            continue
        print(f"   downloading {label}, this can take a while...")
        download(entry["url"], target, label, entry.get("size_bytes", 0))
    return incomplete


def step_workflow(comfy: Path, check: bool) -> None:
    say("Workflow")
    wf_dir = comfy / "user" / "default" / "workflows"
    if not check:
        wf_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / "workflows" / WORKFLOW, wf_dir / WORKFLOW)
    if (wf_dir / WORKFLOW).is_file():
        ok(f"{WORKFLOW} in the workflow library")
    else:
        warn("workflow not installed")


def main() -> None:
    _enable_ansi()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument(
        "--comfyui", default=os.environ.get("COMFYUI_PATH"),
        help="path to a ComfyUI installation (default: ~/ComfyUI, or $COMFYUI_PATH)",
    )
    parser.add_argument(
        "--check", action="store_true",
        help="verify an existing installation, change nothing",
    )
    args = parser.parse_args()

    comfy = Path(args.comfyui or Path.home() / "ComfyUI").expanduser().resolve()
    check = args.check

    say(f"ComfyUI at {comfy}")
    if not (comfy / "main.py").is_file():
        die(f"ComfyUI not found at {comfy}. Pass --comfyui /path/to/ComfyUI")

    found = find_comfy_python(comfy)
    if not found:
        die("No working python found (expected a venv inside the ComfyUI directory)")
    py, version = found
    ok(f"python: {py} ({version})")

    if not shutil.which("git"):
        die("git is required (https://git-scm.com/downloads)")

    custom_nodes = comfy / "custom_nodes"
    wrapper_dir = step_wrapper(custom_nodes, check)
    step_patch(wrapper_dir, check)
    if not check:
        step_deps(py, wrapper_dir)
    step_prep(custom_nodes, check)
    incomplete = step_models(comfy, check)
    step_workflow(comfy, check)
    if incomplete:
        die("models are missing or corrupt; run python install.py without --check")

    say("Done")
    print(
        "Next:\n"
        "  1. Restart ComfyUI.\n"
        "  2. Open http://127.0.0.1:8188 -> Workflows -> Hy3D_Unified\n"
        "  3. Type a prompt (RU or EN) in \"2 · ПРОМПТ (RU/EN)\" node -> Cmd/Ctrl+Enter.\n"
        "\n"
        "First run downloads two small models automatically:\n"
        "  - rembg u2net (background removal), ~176 MB\n"
        "  - Helsinki-NLP/opus-mt-ru-en (RU->EN prompt translation), ~300 MB"
    )


if __name__ == "__main__":
    main()