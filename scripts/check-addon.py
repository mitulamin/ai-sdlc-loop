#!/usr/bin/env python3
"""Check that new-project.sh and bootstrap.sh add this product to an existing project.

Usage: scripts/check-addon.py

Standard library only; needs bash, git and network (the interop case clones aidev-po at one commit).
Fails if:
  - a missing target is not created as a directory with git init on main and this product only
  - an empty target is not a fresh install of this product only
  - an existing project with no tooling loses or gains a template it did not ask for, or gains a git repo
  - a fake aidev-po registration is not left byte-identical, or a re-run is not a no-op
  - a foreign file on one of our paths is overwritten, or anything is written when that clash happens
  - an unedited file of ours is not upgraded, or an unedited file we no longer ship is not removed
  - an edited file of ours is removed or overwritten
  - the overlay extension point does something when it is not given, or writes over an existing file
  - aidev-po's real bootstrap, at the pinned commit, and this bootstrap, in either order, change
    the other product's files
"""
import hashlib
import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEW = ROOT / "scripts" / "new-project.sh"
BOOT = ROOT / "scripts" / "bootstrap.sh"
PIN = "f93e509518430c5e10687e790c341c7dcc121f9b"
AIDE_URL = "https://github.com/mitulamin/aidev-po.git"


def snapshot(folder):
    out = {}
    for path in folder.rglob("*"):
        rel = path.relative_to(folder).as_posix()
        if not path.is_file() or rel == ".git" or rel.startswith(".git/"):
            continue
        out[rel] = path.read_bytes()
    return out


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def run(args, env, cwd=None):
    return subprocess.run(args, capture_output=True, text=True, env=env, cwd=cwd)


def run_tty(argv, env, replies, cwd=None, timeout=90):
    """Run argv on a terminal and reply when each prompt substring appears.

    replies is a list of (prompt, line). The line is sent without an extra decision;
    an empty line is a bare Enter.
    """
    master, slave = pty.openpty()
    proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, cwd=cwd)
    os.close(slave)
    pending = list(replies)
    captured = ""
    window = ""
    deadline = time.time() + timeout
    while time.time() < deadline:
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            text = chunk.decode("utf-8", errors="replace")
            captured += text
            window += text
            if pending and pending[0][0] in window:
                os.write(master, (pending[0][1] + "\n").encode())
                window = window.split(pending[0][0], 1)[1]
                pending.pop(0)
        if proc.poll() is not None:
            while select.select([master], [], [], 0.05)[0]:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                captured += chunk.decode("utf-8", errors="replace")
            break
    if proc.poll() is None:
        proc.kill()
        proc.wait()
    os.close(master)
    return proc.returncode if proc.returncode is not None else 1, captured, pending


def path_without_cursor():
    kept = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if entry and not (Path(entry) / "cursor").exists():
            kept.append(entry)
    return os.pathsep.join(kept)


def base_env(home):
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["PATH"] = path_without_cursor()
    env.pop("AI_SDLC_BOOTSTRAP_LOCATION", None)
    env.pop("AI_SDLC_BOOTSTRAP_NAME", None)
    env.pop("AI_SDLC_BOOTSTRAP_OVERLAY", None)
    env.pop("AI_SDLC_BOOTSTRAP_YES", None)
    env.pop("AI_SDLC_BOOTSTRAP_GIT_INIT", None)
    env.pop("AIDEV_PO_BOOTSTRAP_LOCATION", None)
    env.pop("AIDEV_PO_BOOTSTRAP_NAME", None)
    env.pop("AIDEV_PO_BOOTSTRAP_OVERLAY", None)
    return env


def manifest_problems(project, rel):
    path = project / rel
    if not path.is_file():
        return [f"{rel} is missing"]
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"{rel} is not JSON ({e})"]
    problems = []
    if doc.get("convention") != "drop-in-registration/1":
        problems.append(f"{rel} convention is {doc.get('convention')!r}")
    files = doc.get("files")
    if not isinstance(files, dict):
        return problems + [f"{rel} has no files object"]
    if rel in files:
        problems.append(f"{rel} lists itself")
    for name, digest in files.items():
        file = project / name
        if not file.is_file():
            problems.append(f"{rel} lists {name}, which is missing")
        elif sha256(file.read_bytes()) != digest:
            problems.append(f"{rel} hash for {name} does not match the bytes")
    return problems


def same(before, after, errors, label, skip=()):
    for rel, data in before.items():
        if rel in skip:
            continue
        if rel not in after:
            errors.append(f"{label}: {rel} was removed")
        elif after[rel] != data:
            errors.append(f"{label}: {rel} changed")


def agents_prefix(before, after, errors, label):
    """AGENTS.md may gain this product's marked sections. Earlier bytes stay a prefix."""
    old = before.get("AGENTS.md")
    new = after.get("AGENTS.md")
    if old is None:
        if new is None or b"<!-- ai-sdlc-loop:begin role -->" not in new:
            errors.append(f"{label}: AGENTS.md was not created with this product's role section")
        return
    if new is None or not new.startswith(old):
        errors.append(f"{label}: AGENTS.md lost bytes that were already there")
    elif new.count(b"<!-- ai-sdlc-loop:begin role -->") != 1:
        errors.append(f"{label}: AGENTS.md does not hold this product's role section exactly once")


def new_project(target, env, *extra):
    return run(["bash", str(NEW), *extra, str(target)], env)


def our_bootstrap(parent, name, env, *args):
    e = dict(env, AI_SDLC_BOOTSTRAP_LOCATION=str(parent), AI_SDLC_BOOTSTRAP_NAME=name)
    return run(["bash", str(BOOT), *args], e)


def fetch_aidev_po(dest):
    dest.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
    subprocess.run(["git", "remote", "add", "origin", AIDE_URL], cwd=dest, check=True)
    fetched = subprocess.run(["git", "fetch", "--depth", "1", "origin", PIN], cwd=dest, capture_output=True, text=True)
    if fetched.returncode != 0:
        raise RuntimeError(fetched.stderr.strip() or fetched.stdout.strip() or "git fetch failed")
    subprocess.run(["git", "checkout", "--detach", "FETCH_HEAD"], cwd=dest, check=True, capture_output=True)
    got = subprocess.run(["git", "rev-parse", "HEAD"], cwd=dest, capture_output=True, text=True, check=True).stdout.strip()
    if got != PIN:
        raise RuntimeError(f"aidev-po HEAD is {got}, expected {PIN}")


def po_bootstrap(po, target, env):
    return run(["bash", str(po / "scripts" / "bootstrap.sh"), str(target)], env, cwd=po)


def check_manifest_pair(project, errors, label):
    for rel in (".ai-sdlc/install.json", ".aidev-po/install.json"):
        if (project / rel).is_file():
            for problem in manifest_problems(project, rel):
                errors.append(f"{label}: {problem}")


def check_interop(po, tmp, env, errors):
    # Order A: aidev-po creates the project, then this bootstrap adds itself.
    parent_a = tmp / "order-a"
    parent_a.mkdir()
    proj_a = parent_a / "proj"
    first = po_bootstrap(po, proj_a, env)
    if first.returncode != 0 or not (proj_a / ".aidev-po" / "install.json").is_file():
        errors.append(f"order A: aidev-po bootstrap failed: {first.stderr.strip() or first.stdout.strip()}")
        return
    before = snapshot(proj_a)
    second = our_bootstrap(parent_a, "proj", env, "--yes")
    if second.returncode != 0:
        errors.append(f"order A: our bootstrap failed: {second.stderr.strip() or second.stdout.strip()}")
        return
    after = snapshot(proj_a)
    same(before, after, errors, "order A", skip=("AGENTS.md",))
    agents_prefix(before, after, errors, "order A")
    if "Found aidev-po" not in second.stdout and "Found aidev-po" not in second.stderr:
        errors.append("order A: our bootstrap did not say it found aidev-po")
    if not (proj_a / ".cursor" / "agents" / "SDLC.md").is_file():
        errors.append("order A: our SDLC was not installed")
    if not (proj_a / ".cursor" / "agents" / "po-learn-producer.md").is_file():
        errors.append("order A: aidev-po's po-learn-producer.md is missing")
    if b"Installed from ai-sdlc-loop" not in (proj_a / ".cursor" / "agents" / "learn-producer.md").read_bytes():
        errors.append("order A: learn-producer.md is not this product's file")
    check_manifest_pair(proj_a, errors, "order A")
    again = our_bootstrap(parent_a, "proj", env, "--yes")
    if again.returncode != 0:
        errors.append(f"order A re-run failed: {again.stderr.strip()}")
    else:
        same(after, snapshot(proj_a), errors, "order A re-run")

    # Order B: this bootstrap creates the project, aidev-po adds itself, then we run again.
    parent_b = tmp / "order-b"
    parent_b.mkdir()
    made = our_bootstrap(parent_b, "proj", env)
    proj_b = parent_b / "proj"
    if made.returncode != 0 or not (proj_b / ".ai-sdlc" / "install.json").is_file():
        errors.append(f"order B: our bootstrap failed: {made.stderr.strip() or made.stdout.strip()}")
        return
    ours = snapshot(proj_b)
    added = po_bootstrap(po, proj_b, env)
    if added.returncode != 0:
        errors.append(f"order B: aidev-po bootstrap failed: {added.stderr.strip() or added.stdout.strip()}")
        return
    mid = snapshot(proj_b)
    same(ours, mid, errors, "order B")
    if not (proj_b / ".cursor" / "agents" / "po.md").is_file():
        errors.append("order B: aidev-po's po.md was not installed")
    theirs = {rel: data for rel, data in mid.items() if rel not in ours}
    if ".aidev-po/install.json" not in theirs:
        errors.append("order B: aidev-po did not register .aidev-po/install.json")
    check_manifest_pair(proj_b, errors, "order B")
    rerun = our_bootstrap(parent_b, "proj", env, "--yes")
    if rerun.returncode != 0:
        errors.append(f"order B re-run failed: {rerun.stderr.strip()}")
        return
    final = snapshot(proj_b)
    same(ours, final, errors, "order B re-run, our files")
    for rel, data in theirs.items():
        if final.get(rel) != data:
            errors.append(f"order B re-run changed aidev-po file {rel}")


def check_local(tmp, env, errors):
    # Missing: create the directory and the git repository, and install only this product.
    missing = tmp / "missing" / "deep" / "app"
    r = new_project(missing, env, "--harness", "cursor")
    if r.returncode != 0:
        errors.append(f"missing: exited {r.returncode}: {r.stderr.strip()}")
    elif not missing.is_dir() or not (missing / ".git").is_dir():
        errors.append("missing: the directory or the git repository was not created")
    else:
        head = run(["git", "-C", str(missing), "symbolic-ref", "--short", "HEAD"], env)
        if head.stdout.strip() != "main":
            errors.append(f"missing: branch is {head.stdout.strip()!r}, expected main")
        if run(["git", "-C", str(missing), "rev-parse", "--verify", "-q", "HEAD"], env).returncode == 0:
            errors.append("missing: a commit was made")
        doc = json.loads((missing / ".ai-sdlc" / "install.json").read_text(encoding="utf-8"))
        if doc.get("tool") != "ai-sdlc" or doc.get("convention") != "drop-in-registration/1":
            errors.append(f"missing: manifest identity is {doc.get('tool')!r} {doc.get('convention')!r}")
        if any(name.startswith(".aidev-po") for name in snapshot(missing)):
            errors.append("missing: a foreign product file was written")
        for problem in manifest_problems(missing, ".ai-sdlc/install.json"):
            errors.append(f"missing: {problem}")
        before = snapshot(missing)
        again = new_project(missing, env, "--yes", "--harness", "cursor")
        if again.returncode != 0:
            errors.append(f"missing re-run failed: {again.stderr.strip()}")
        elif snapshot(missing) != before:
            errors.append("missing re-run changed the project")

    # Empty: the template and this product only.
    empty = tmp / "empty"
    empty.mkdir()
    r = new_project(empty, env, "--harness", "cursor")
    if r.returncode != 0 or not (empty / "AGENTS.md").is_file() or not (empty / ".git").is_dir():
        errors.append(f"empty: exited {r.returncode}: {r.stderr.strip()}")
    elif (empty / ".aidev-po").exists():
        errors.append("empty: another product was installed")

    # Existing, no tooling: keep their files, do not copy our template, do not git init.
    plain = tmp / "plain"
    plain.mkdir()
    (plain / "README.md").write_text("# Mine\n", encoding="utf-8")
    (plain / "src").mkdir()
    (plain / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    parent = tmp / "plain-parent"
    parent.mkdir()
    project = parent / "plain"
    shutil.copytree(plain, project)
    refused = our_bootstrap(parent, "plain", env)
    if refused.returncode == 0 or "Nothing was written" not in refused.stderr:
        errors.append(f"existing without --yes was not refused: {refused.returncode} {refused.stderr.strip()!r}")
    if (project / "README.md").read_text(encoding="utf-8") != "# Mine\n" or (project / ".cursor").exists():
        errors.append("existing without --yes wrote into the folder")
    bare = tmp / "bare"
    shutil.copytree(plain, bare)
    held = our_bootstrap(tmp, "bare", env, "--yes", "--no-git-init")
    if held.returncode != 0:
        errors.append(f"--no-git-init: {held.stderr.strip() or held.stdout.strip()}")
    elif (bare / ".git").exists():
        errors.append("--no-git-init created a Git repository")
    elif not (bare / ".cursor" / "agents" / "SDLC.md").is_file():
        errors.append("--no-git-init did not install the SDLC")
    r = our_bootstrap(parent, "plain", env, "--yes")
    if r.returncode != 0:
        errors.append(f"existing, no tooling: {r.stderr.strip() or r.stdout.strip()}")
    else:
        if (project / "README.md").read_text(encoding="utf-8") != "# Mine\n":
            errors.append("existing, no tooling: README changed")
        if (project / "src" / "app.py").read_text(encoding="utf-8") != "print('ok')\n":
            errors.append("existing, no tooling: source changed")
        if not (project / ".git").is_dir():
            errors.append("existing, no tooling: the non-interactive default did not initialise Git")
        if (project / "PROCESS.md").exists():
            errors.append("existing, no tooling: the template was copied onto the project")
        agents = (project / "AGENTS.md").read_bytes() if (project / "AGENTS.md").is_file() else b""
        if agents.count(b"<!-- ai-sdlc-loop:begin role -->") != 1 or b"Profile:" in agents:
            errors.append("existing, no tooling: AGENTS.md is not just this product's added sections")
        if not (project / "START-HERE.md").is_file() or not (project / ".cursor" / "rules" / "ai-sdlc-bootstrap.mdc").is_file():
            errors.append("existing, no tooling: bootstrap files were not added")
        if not (project / ".cursor" / "agents" / "SDLC.md").is_file():
            errors.append("existing, no tooling: the SDLC was not installed")

    # Existing, with a fake aidev-po registration. Every byte of theirs stays.
    foreign = tmp / "foreign"
    foreign.mkdir()
    po_agent = foreign / ".cursor" / "agents" / "po.md"
    po_agent.parent.mkdir(parents=True)
    po_agent.write_text("---\nname: po\n---\n# po\n", encoding="utf-8")
    po_rule = foreign / ".cursor" / "rules" / "aidev-po-bootstrap.mdc"
    po_rule.parent.mkdir(parents=True)
    po_rule.write_text("---\ndescription: po\n---\npo\n", encoding="utf-8")
    po_learn = foreign / ".cursor" / "agents" / "po-learn-producer.md"
    po_learn.write_text("# po learn\n", encoding="utf-8")
    (foreign / "AGENTS.md").write_text("# Their rules\n", encoding="utf-8")
    (foreign / ".cursor" / "mcp.json").write_text('{"mcpServers": {"po-tools": {"command": "po"}}}\n', encoding="utf-8")
    (foreign / ".cursor" / "hooks.json").write_text('{"version": 1, "hooks": {"sessionStart": [{"command": "po.sh"}]}}\n', encoding="utf-8")
    (foreign / "notes").mkdir()
    (foreign / "notes" / "keep.txt").write_text("keep\n", encoding="utf-8")
    owned = {
        ".cursor/agents/po.md": sha256(po_agent.read_bytes()),
        ".cursor/agents/po-learn-producer.md": sha256(po_learn.read_bytes()),
        ".cursor/rules/aidev-po-bootstrap.mdc": sha256(po_rule.read_bytes()),
    }
    manifest = {
        "tool": "aidev-po",
        "convention": "drop-in-registration/1",
        "harness": "cursor",
        "source": {"repo": AIDE_URL[:-4] if AIDE_URL.endswith(".git") else AIDE_URL, "sha": PIN},
        "files": owned,
    }
    man_path = foreign / ".aidev-po" / "install.json"
    man_path.parent.mkdir()
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    detected = run([sys.executable, str(ROOT / "scripts" / "install-harness.py"), "--detect", str(foreign)], env)
    if detected.returncode != 0 or '"aidev-po"' not in detected.stdout:
        errors.append(f"detect did not report aidev-po: {detected.stdout!r} {detected.stderr!r}")
    before = snapshot(foreign)
    r = new_project(foreign, env, "--yes", "--harness", "cursor", "--bootstrap")
    if r.returncode != 0:
        errors.append(f"foreign: exited {r.returncode}: {r.stderr.strip()}")
    else:
        after = snapshot(foreign)
        same(before, after, errors, "foreign", skip=("AGENTS.md",))
        agents_prefix(before, after, errors, "foreign")
        if "Found aidev-po" not in r.stdout:
            errors.append("foreign: the installer did not say it found aidev-po")
        if b"Installed from ai-sdlc-loop" not in (foreign / ".cursor" / "agents" / "learn-producer.md").read_bytes():
            errors.append("foreign: our learn-producer was not installed beside po-learn-producer")
        if not (foreign / "AGENTS.md").read_bytes().startswith(b"# Their rules\n"):
            errors.append("foreign: AGENTS.md lost the text that was already there")
        again = new_project(foreign, env, "--yes", "--harness", "cursor", "--bootstrap")
        if again.returncode != 0 or snapshot(foreign) != after:
            errors.append(f"foreign re-run was not a no-op: {again.stderr.strip()}")

    # A foreign file on our path: refuse, and write nothing.
    clash = tmp / "clash"
    clash.mkdir()
    taken = clash / ".cursor" / "agents"
    taken.mkdir(parents=True)
    (taken / "SDLC.md").write_text("not ours\n", encoding="utf-8")
    (clash / "README.md").write_text("stay\n", encoding="utf-8")
    r = new_project(clash, env, "--yes", "--harness", "cursor")
    if r.returncode == 0 or "nothing was written" not in r.stderr or "SDLC.md" not in r.stderr:
        errors.append(f"clash was not refused clearly: {r.returncode} {r.stderr.strip()!r}")
    if (taken / "SDLC.md").read_text(encoding="utf-8") != "not ours\n":
        errors.append("clash: SDLC.md was overwritten")
    if (clash / "README.md").read_text(encoding="utf-8") != "stay\n":
        errors.append("clash: README.md changed")
    if (clash / ".ai-sdlc" / "install.json").exists() or (clash / ".cursor" / "agents" / "plan-producer.md").exists():
        errors.append("clash: files were written after the refusal")

    # Upgrade in place, stale removal, and the overlay point. Done on a copy of the missing install.
    if (missing / ".ai-sdlc" / "install.json").is_file():
        copy = tmp / "upgrade"
        shutil.copytree(missing, copy, symlinks=True)
        doc_path = copy / ".ai-sdlc" / "install.json"
        doc = json.loads(doc_path.read_text(encoding="utf-8"))
        coord = copy / ".cursor" / "agents" / "SDLC.md"
        old = "old SDLC\n"
        coord.write_text(old, encoding="utf-8")
        doc["files"][".cursor/agents/SDLC.md"] = sha256(old.encode("utf-8"))
        obsolete = copy / ".ai-sdlc" / "obsolete.md"
        obsolete.write_text("gone\n", encoding="utf-8")
        doc["files"][".ai-sdlc/obsolete.md"] = sha256(b"gone\n")
        edited = copy / ".ai-sdlc" / "edited.md"
        edited.write_text("edited\n", encoding="utf-8")
        doc["files"][".ai-sdlc/edited.md"] = sha256(b"other\n")
        doc_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        canonical = (missing / ".cursor" / "agents" / "SDLC.md").read_bytes()
        r = new_project(copy, env, "--yes", "--harness", "cursor")
        if r.returncode != 0:
            errors.append(f"upgrade: {r.stderr.strip()}")
        else:
            if coord.read_bytes() != canonical:
                errors.append("upgrade: an unedited owned file was not replaced with the current install")
            if obsolete.exists():
                errors.append("upgrade: an unedited file this product no longer ships was left behind")
            if edited.read_text(encoding="utf-8") != "edited\n":
                errors.append("upgrade: an edited file was removed or rewritten")
        overlay = tmp / "overlay"
        (overlay / "notes").mkdir(parents=True)
        (overlay / "notes" / "from-overlay.txt").write_text("hi\n", encoding="utf-8")
        r = new_project(copy, env, "--yes", "--harness", "cursor", "--overlay", str(overlay))
        added = copy / "notes" / "from-overlay.txt"
        if r.returncode != 0 or added.read_text(encoding="utf-8") != "hi\n":
            errors.append(f"overlay: {r.returncode} {r.stderr.strip()}")
        else:
            listed = json.loads((copy / ".ai-sdlc" / "install.json").read_text(encoding="utf-8"))["files"]
            if "notes/from-overlay.txt" not in listed:
                errors.append("overlay: the extra file was not registered")
        r = new_project(copy, env, "--yes", "--harness", "cursor")
        if r.returncode != 0 or added.exists():
            errors.append("overlay: a later install without the overlay left the unedited extra file")
        (copy / "notes").mkdir(exist_ok=True)
        (copy / "notes" / "keep.txt").write_text("keep\n", encoding="utf-8")
        bad = tmp / "bad-overlay"
        (bad / "notes").mkdir(parents=True)
        (bad / "notes" / "keep.txt").write_text("nope\n", encoding="utf-8")
        (bad / "notes" / "new.txt").write_text("new\n", encoding="utf-8")
        before = snapshot(copy)
        r = new_project(copy, env, "--yes", "--harness", "cursor", "--overlay", str(bad))
        if r.returncode == 0 or "nothing was written" not in r.stderr:
            errors.append(f"overlay clash was not refused: {r.returncode} {r.stderr.strip()!r}")
        if snapshot(copy) != before:
            errors.append("overlay clash wrote or removed a file")

    # A local edit of our own file stops the upgrade and names every edited path.
    if (missing / ".cursor" / "agents" / "SDLC.md").is_file():
        edited_tree = tmp / "local-edits"
        shutil.copytree(missing, edited_tree, symlinks=True)
        coord = edited_tree / ".cursor" / "agents" / "SDLC.md"
        plan = edited_tree / ".cursor" / "agents" / "plan-producer.md"
        coord.write_text(coord.read_text(encoding="utf-8") + "\nlocal edit\n", encoding="utf-8")
        plan.write_text(plan.read_text(encoding="utf-8") + "\nlocal edit\n", encoding="utf-8")
        before = snapshot(edited_tree)
        r = new_project(edited_tree, env, "--yes", "--harness", "cursor")
        text = r.stderr
        if r.returncode == 0:
            errors.append("local edits: the install continued")
        for needle in (
            "Detected local edits to this product's own files:",
            ".cursor/agents/SDLC.md",
            ".cursor/agents/plan-producer.md",
            "Halted rather than overwrite them.",
            "Nothing was written.",
        ):
            if needle not in text:
                errors.append(f"local edits: message lacks {needle!r}: {text!r}")
        if snapshot(edited_tree) != before:
            errors.append("local edits: files changed after the halt")
        parent = edited_tree.parent
        boot = our_bootstrap(parent, edited_tree.name, env, "--yes")
        if boot.returncode == 0 or "Detected local edits to this product's own files:" not in boot.stderr:
            errors.append(f"local edits via bootstrap: {boot.returncode} {boot.stderr.strip()!r}")
        elif ".cursor/agents/SDLC.md" not in boot.stderr or "Halted rather than overwrite them." not in boot.stderr:
            errors.append(f"local edits via bootstrap did not list the halt: {boot.stderr.strip()!r}")
        if snapshot(edited_tree) != before:
            errors.append("local edits via bootstrap wrote files")

    # Non-interactive flags, and the questions on a terminal.
    flags = tmp / "flags"
    flags.mkdir()
    (flags / "mine.txt").write_text("mine\n", encoding="utf-8")
    r = new_project(flags, env, "--harness", "cursor")
    if r.returncode == 0 or "--yes" not in r.stderr or "Nothing was written" not in r.stderr:
        errors.append(f"non-interactive non-empty without --yes: {r.returncode} {r.stderr.strip()!r}")
    if (flags / "mine.txt").read_text(encoding="utf-8") != "mine\n" or (flags / ".cursor").exists():
        errors.append("non-interactive refusal wrote files")
    yes_env = dict(env, AI_SDLC_BOOTSTRAP_YES="1", AI_SDLC_BOOTSTRAP_GIT_INIT="0")
    r = new_project(flags, yes_env, "--harness", "cursor")
    if r.returncode != 0 or (flags / ".git").exists() or not (flags / ".cursor" / "agents" / "SDLC.md").is_file():
        errors.append(f"YES=1 and GIT_INIT=0: {r.returncode} {r.stderr.strip()!r}")
    if (flags / "mine.txt").read_text(encoding="utf-8") != "mine\n":
        errors.append("YES=1 overwrote an existing file")
    explicit = tmp / "explicit-git"
    r = new_project(explicit, env, "--no-git-init", "--harness", "none")
    if r.returncode != 0 or (explicit / ".git").exists() or not (explicit / "README.md").is_file():
        errors.append(f"--no-git-init on a missing folder: {r.returncode} {r.stderr.strip()!r}")
    with_git = tmp / "with-git"
    r = new_project(with_git, env, "--git-init", "--harness", "none")
    if r.returncode != 0 or not (with_git / ".git").is_dir():
        errors.append(f"--git-init on a missing folder: {r.returncode} {r.stderr.strip()!r}")

    home = tmp / "pty-home"
    home.mkdir()
    pty_env = dict(env, HOME=str(home))
    declined = home / "declined"
    declined.mkdir()
    (declined / "keep.txt").write_text("keep\n", encoding="utf-8")
    code, out, left = run_tty(
        ["bash", str(BOOT)], pty_env,
        [("Type a number", "1"), ("What would you like to call", "declined"),
         ("Are you sure you want me to work in this folder?", "n")],
    )
    if code != 0 or left or "Stopped without changing anything." not in out:
        errors.append(f"terminal no: code {code} left {left!r} out {out[-400:]!r}")
    if (declined / "keep.txt").read_text(encoding="utf-8") != "keep\n" or (declined / ".cursor").exists():
        errors.append("terminal no wrote files")
    added = home / "added"
    added.mkdir()
    (added / "keep.txt").write_text("keep\n", encoding="utf-8")
    code, out, left = run_tty(
        ["bash", str(BOOT)], pty_env,
        [("Type a number", "1"), ("What would you like to call", "added"),
         ("Are you sure you want me to work in this folder?", "y"),
         ("Initialise one?", "n")],
    )
    if code != 0 or left:
        errors.append(f"terminal yes, no git: code {code} left {left!r} out {out[-500:]!r}")
    elif not (added / ".cursor" / "agents" / "SDLC.md").is_file() or (added / ".git").exists():
        errors.append("terminal yes, no git: install or git state is wrong")
    elif (added / "keep.txt").read_text(encoding="utf-8") != "keep\n":
        errors.append("terminal yes overwrote keep.txt")
    gitted = home / "gitted"
    gitted.mkdir()
    (gitted / "keep.txt").write_text("keep\n", encoding="utf-8")
    code, out, left = run_tty(
        ["bash", str(BOOT)], pty_env,
        [("Type a number", "1"), ("What would you like to call", "gitted"),
         ("Are you sure you want me to work in this folder?", "y"),
         ("Initialise one?", "")],
    )
    if code != 0 or left or not (gitted / ".git").is_dir():
        errors.append(f"terminal yes, git default: code {code} left {left!r} git {(gitted / '.git').exists()} out {out[-400:]!r}")
    direct = tmp / "direct-no"
    direct.mkdir()
    (direct / "keep.txt").write_text("keep\n", encoding="utf-8")
    code, out, left = run_tty(
        ["bash", str(NEW), "--harness", "none", str(direct)], pty_env,
        [("Are you sure you want me to work in this folder?", "n")],
    )
    if code != 0 or left or (direct / "AGENTS.md").exists():
        errors.append(f"new-project terminal no: code {code} left {left!r}")
    direct_git = tmp / "direct-git"
    direct_git.mkdir()
    (direct_git / "keep.txt").write_text("keep\n", encoding="utf-8")
    code, out, left = run_tty(
        ["bash", str(NEW), "--yes", "--harness", "none", str(direct_git)], pty_env,
        [("Initialise one?", "y")],
    )
    if code != 0 or left or not (direct_git / ".git").is_dir():
        errors.append(f"new-project terminal git yes: code {code} left {left!r}")
    elif (direct_git / "keep.txt").read_text(encoding="utf-8") != "keep\n":
        errors.append("new-project terminal git yes overwrote keep.txt")


def main():
    errors = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        home = tmp / "home"
        home.mkdir()
        env = base_env(home)
        check_local(tmp, env, errors)
        po = tmp / "aidev-po"
        try:
            fetch_aidev_po(po)
        except (OSError, subprocess.CalledProcessError, RuntimeError) as e:
            errors.append(f"could not fetch aidev-po at {PIN}: {e}")
        else:
            check_interop(po, tmp, env, errors)
        leaked = [p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()]
        if leaked:
            errors.append("files written outside the projects, in the home folder: " + ", ".join(leaked))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("addon install: missing, empty, existing, foreign, re-run, and aidev-po at " + PIN[:12] + " in both orders")
    return 0


if __name__ == "__main__":
    sys.exit(main())
