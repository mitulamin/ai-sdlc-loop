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
import shutil
import subprocess
import sys
import tempfile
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


def same(before, after, errors, label):
    for rel, data in before.items():
        if rel not in after:
            errors.append(f"{label}: {rel} was removed")
        elif after[rel] != data:
            errors.append(f"{label}: {rel} changed")


def new_project(target, env, *extra):
    return run(["bash", str(NEW), *extra, str(target)], env)


def our_bootstrap(parent, name, env):
    return run(["bash", str(BOOT)], dict(env, AI_SDLC_BOOTSTRAP_LOCATION=str(parent), AI_SDLC_BOOTSTRAP_NAME=name))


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
    second = our_bootstrap(parent_a, "proj", env)
    if second.returncode != 0:
        errors.append(f"order A: our bootstrap failed: {second.stderr.strip() or second.stdout.strip()}")
        return
    after = snapshot(proj_a)
    same(before, after, errors, "order A")
    if "Found aidev-po" not in second.stdout and "Found aidev-po" not in second.stderr:
        errors.append("order A: our bootstrap did not say it found aidev-po")
    if not (proj_a / ".cursor" / "agents" / "coordinator.md").is_file():
        errors.append("order A: our coordinator was not installed")
    if not (proj_a / ".cursor" / "agents" / "po-learn-producer.md").is_file():
        errors.append("order A: aidev-po's po-learn-producer.md is missing")
    if b"Installed from ai-sdlc-loop" not in (proj_a / ".cursor" / "agents" / "learn-producer.md").read_bytes():
        errors.append("order A: learn-producer.md is not this product's file")
    check_manifest_pair(proj_a, errors, "order A")
    again = our_bootstrap(parent_a, "proj", env)
    if again.returncode != 0:
        errors.append(f"order A re-run failed: {again.stderr.strip()}")
    else:
        same(before, snapshot(proj_a), errors, "order A re-run")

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
    rerun = our_bootstrap(parent_b, "proj", env)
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
        again = new_project(missing, env, "--harness", "cursor")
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
    r = our_bootstrap(parent, "plain", env)
    if r.returncode != 0:
        errors.append(f"existing, no tooling: {r.stderr.strip() or r.stdout.strip()}")
    else:
        if (project / "README.md").read_text(encoding="utf-8") != "# Mine\n":
            errors.append("existing, no tooling: README changed")
        if (project / "src" / "app.py").read_text(encoding="utf-8") != "print('ok')\n":
            errors.append("existing, no tooling: source changed")
        if (project / ".git").exists():
            errors.append("existing, no tooling: git init was run on a folder that already had files")
        if (project / "AGENTS.md").exists() or (project / "PROCESS.md").exists():
            errors.append("existing, no tooling: the template was copied onto the project")
        if not (project / "START-HERE.md").is_file() or not (project / ".cursor" / "rules" / "ai-sdlc-bootstrap.mdc").is_file():
            errors.append("existing, no tooling: bootstrap files were not added")
        if not (project / ".cursor" / "agents" / "coordinator.md").is_file():
            errors.append("existing, no tooling: the coordinator was not installed")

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
    r = new_project(foreign, env, "--harness", "cursor", "--bootstrap")
    if r.returncode != 0:
        errors.append(f"foreign: exited {r.returncode}: {r.stderr.strip()}")
    else:
        after = snapshot(foreign)
        same(before, after, errors, "foreign")
        if "Found aidev-po" not in r.stdout:
            errors.append("foreign: the installer did not say it found aidev-po")
        if b"Installed from ai-sdlc-loop" not in (foreign / ".cursor" / "agents" / "learn-producer.md").read_bytes():
            errors.append("foreign: our learn-producer was not installed beside po-learn-producer")
        if (foreign / "AGENTS.md").read_text(encoding="utf-8") != "# Their rules\n":
            errors.append("foreign: AGENTS.md was edited")
        again = new_project(foreign, env, "--harness", "cursor", "--bootstrap")
        if again.returncode != 0 or snapshot(foreign) != after:
            errors.append(f"foreign re-run was not a no-op: {again.stderr.strip()}")

    # A foreign file on our path: refuse, and write nothing.
    clash = tmp / "clash"
    clash.mkdir()
    taken = clash / ".cursor" / "agents"
    taken.mkdir(parents=True)
    (taken / "coordinator.md").write_text("not ours\n", encoding="utf-8")
    (clash / "README.md").write_text("stay\n", encoding="utf-8")
    r = new_project(clash, env, "--harness", "cursor")
    if r.returncode == 0 or "nothing was written" not in r.stderr or "coordinator.md" not in r.stderr:
        errors.append(f"clash was not refused clearly: {r.returncode} {r.stderr.strip()!r}")
    if (taken / "coordinator.md").read_text(encoding="utf-8") != "not ours\n":
        errors.append("clash: coordinator.md was overwritten")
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
        coord = copy / ".cursor" / "agents" / "coordinator.md"
        old = "old coordinator\n"
        coord.write_text(old, encoding="utf-8")
        doc["files"][".cursor/agents/coordinator.md"] = sha256(old.encode("utf-8"))
        obsolete = copy / ".ai-sdlc" / "obsolete.md"
        obsolete.write_text("gone\n", encoding="utf-8")
        doc["files"][".ai-sdlc/obsolete.md"] = sha256(b"gone\n")
        edited = copy / ".ai-sdlc" / "edited.md"
        edited.write_text("edited\n", encoding="utf-8")
        doc["files"][".ai-sdlc/edited.md"] = sha256(b"other\n")
        doc_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        canonical = (missing / ".cursor" / "agents" / "coordinator.md").read_bytes()
        r = new_project(copy, env, "--harness", "cursor")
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
        r = new_project(copy, env, "--harness", "cursor", "--overlay", str(overlay))
        added = copy / "notes" / "from-overlay.txt"
        if r.returncode != 0 or added.read_text(encoding="utf-8") != "hi\n":
            errors.append(f"overlay: {r.returncode} {r.stderr.strip()}")
        else:
            listed = json.loads((copy / ".ai-sdlc" / "install.json").read_text(encoding="utf-8"))["files"]
            if "notes/from-overlay.txt" not in listed:
                errors.append("overlay: the extra file was not registered")
        r = new_project(copy, env, "--harness", "cursor")
        if r.returncode != 0 or added.exists():
            errors.append("overlay: a later install without the overlay left the unedited extra file")
        (copy / "notes").mkdir(exist_ok=True)
        (copy / "notes" / "keep.txt").write_text("keep\n", encoding="utf-8")
        bad = tmp / "bad-overlay"
        (bad / "notes").mkdir(parents=True)
        (bad / "notes" / "keep.txt").write_text("nope\n", encoding="utf-8")
        (bad / "notes" / "new.txt").write_text("new\n", encoding="utf-8")
        before = snapshot(copy)
        r = new_project(copy, env, "--harness", "cursor", "--overlay", str(bad))
        if r.returncode == 0 or "nothing was written" not in r.stderr:
            errors.append(f"overlay clash was not refused: {r.returncode} {r.stderr.strip()!r}")
        if snapshot(copy) != before:
            errors.append("overlay clash wrote or removed a file")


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
