#!/usr/bin/env python3
"""Check that bootstrap adds this product's AGENTS.md sections and leaves other text unchanged.

Usage: scripts/check-agents-md.py

Standard library only; needs bash and git. Bootstraps scratch folders with HOME pointed
at a temporary folder and a fake cursor first on PATH. Fails if:
  - an empty folder does not get AGENTS.md with each of this product's sections exactly once
  - a folder whose AGENTS.md already holds the other tools' marked sections, plus other text,
    does not keep that original content byte-for-byte as a prefix, or duplicates a section
  - a second run changes AGENTS.md or duplicates a section
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash") or "/bin/bash"
OURS = "<!-- ai-sdlc-loop:begin role -->"
OURS_END = "<!-- ai-sdlc-loop:end role -->"
OTHER = """# Shared rules

Keep this sentence exactly.

<!-- aidev-discovery:begin role -->
## Discovery

aidev-discovery leads discovery.
<!-- aidev-discovery:end role -->

<!-- aidev-po:begin role -->
## Product

aidev-po (agent `po`) leads product definition and specs.
<!-- aidev-po:end role -->

Trailing line with no extra blank line.
"""


def fake_cursor(folder):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "cursor"
    path.write_text("#!/bin/sh\nexit 127\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def run_bootstrap(checkout, parent, name, env, extra_args=()):
    e = dict(env, AI_SDLC_BOOTSTRAP_LOCATION=str(parent), AI_SDLC_BOOTSTRAP_NAME=name)
    return subprocess.run([BASH, str(checkout / "scripts" / "bootstrap.sh"), *extra_args],
                          cwd=checkout.parent, capture_output=True, text=True, env=e)


def counts(text):
    markers = (
        OURS, OURS_END,
        "<!-- aidev-discovery:begin role -->", "<!-- aidev-discovery:end role -->",
        "<!-- aidev-po:begin role -->", "<!-- aidev-po:end role -->",
    )
    return {m: text.count(m) for m in markers}


def main():
    errors = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        home = tmp / "home"
        home.mkdir()
        stub = tmp / "bin"
        fake_cursor(stub)
        env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_NOSYSTEM="1")
        env["PATH"] = f"{stub}{os.pathsep}{env['PATH']}"
        checkout = tmp / "ai-sdlc-loop"
        shutil.copytree(ROOT, checkout, ignore=shutil.ignore_patterns(".git", "__pycache__"), symlinks=True)

        empty_parent = tmp / "empty"
        empty_parent.mkdir()
        r = run_bootstrap(checkout, empty_parent, "app", env)
        project = empty_parent / "app"
        if r.returncode != 0:
            errors.append(f"empty folder: bootstrap exited {r.returncode}: {r.stderr.strip()}")
        elif not (project / "AGENTS.md").is_file():
            errors.append("empty folder: AGENTS.md was not created")
        else:
            text = (project / "AGENTS.md").read_text(encoding="utf-8")
            if text.count(OURS) != 1 or text.count(OURS_END) != 1:
                errors.append("empty folder: this product's role section is not present exactly once")
            if "ai-sdlc-loop (agent `SDLC`) leads plan, build, test and ship" not in text:
                errors.append("empty folder: the role section does not say SDLC leads plan, build, test and ship")
            before = (project / "AGENTS.md").read_bytes()
            again = run_bootstrap(checkout, empty_parent, "app", env, extra_args=("--yes",))
            if again.returncode != 0:
                errors.append(f"empty folder re-run failed: {again.stderr.strip()}")
            elif (project / "AGENTS.md").read_bytes() != before:
                errors.append("empty folder re-run changed AGENTS.md")

        shared_parent = tmp / "shared"
        shared_parent.mkdir()
        shared = shared_parent / "app"
        shared.mkdir()
        original = OTHER.encode("utf-8")
        (shared / "AGENTS.md").write_bytes(original)
        (shared / "notes.txt").write_text("keep\n", encoding="utf-8")
        r = run_bootstrap(checkout, shared_parent, "app", env, extra_args=("--yes",))
        if r.returncode != 0:
            errors.append(f"shared folder: bootstrap exited {r.returncode}: {r.stderr.strip()}")
        else:
            after = (shared / "AGENTS.md").read_bytes()
            if not after.startswith(original):
                errors.append("shared folder: text outside the new sections was not left byte-for-byte unchanged")
            text = after.decode("utf-8")
            for marker, n in counts(text).items():
                if n != 1:
                    errors.append(f"shared folder: {marker} appears {n} times")
            if (shared / "notes.txt").read_text(encoding="utf-8") != "keep\n":
                errors.append("shared folder: an unrelated file changed")
            again = run_bootstrap(checkout, shared_parent, "app", env, extra_args=("--yes",))
            if again.returncode != 0:
                errors.append(f"shared folder re-run failed: {again.stderr.strip()}")
            elif (shared / "AGENTS.md").read_bytes() != after:
                errors.append("shared folder re-run changed AGENTS.md")
            elif any(n != 1 for n in counts((shared / "AGENTS.md").read_text(encoding="utf-8")).values()):
                errors.append("shared folder re-run duplicated a section")

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("bootstrap adds each AGENTS.md section once and leaves other content unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
