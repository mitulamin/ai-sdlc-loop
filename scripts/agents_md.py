#!/usr/bin/env python3
"""Add this product's AGENTS.md sections without changing any other text.

Usage: scripts/agents_md.py <project-dir>

Standard library only. The shared convention with aidev-discovery and aidev-po:

- Each tool owns sections wrapped in
  `<!-- <tool-id>:begin <section-id> -->` ... `<!-- <tool-id>:end <section-id> -->`.
  This product's tool id is `ai-sdlc-loop`.
- When AGENTS.md does not exist, create it containing this product's sections.
- When it exists, append only the sections whose begin markers are missing.
  Text outside those markers is left byte-for-byte as it was. A section that is
  already present is not duplicated. A second run is a no-op.

The role section is what agents read to route work: aidev-discovery leads
discovery; aidev-po (agent `po`) leads product definition and specs; this
product (agent `SDLC`) leads plan, build, test and ship.
"""
import sys
from pathlib import Path

TOOL = "ai-sdlc-loop"

ROLE = """## Who leads which work

- aidev-discovery leads discovery.
- aidev-po (agent `po`) leads product definition and specs.
- ai-sdlc-loop (agent `SDLC`) leads plan, build, test and ship.

Route each request to the agent that leads that work. SDLC does not take a session that belongs to discovery or to product definition."""

SECTIONS = (("role", ROLE),)


def marker(kind, section_id):
    return f"<!-- {TOOL}:{kind} {section_id} -->"


def section_block(section_id, body):
    return f"{marker('begin', section_id)}\n{body.rstrip()}\n{marker('end', section_id)}\n"


def present(text, section_id):
    return marker("begin", section_id) in text


def apply(project):
    """Write missing sections. Return True when the file changed."""
    path = Path(project) / "AGENTS.md"
    if path.exists() and not path.is_file():
        raise SystemExit(f"{path} exists and is not a file, so AGENTS.md was left alone.")
    if not path.exists():
        path.write_text("".join(section_block(sid, body) for sid, body in SECTIONS), encoding="utf-8")
        return True
    original = path.read_bytes()
    text = original.decode("utf-8")
    missing = [(sid, body) for sid, body in SECTIONS if not present(text, sid)]
    if not missing:
        return False
    addition = "".join(section_block(sid, body) for sid, body in missing).encode("utf-8")
    if original and not original.endswith(b"\n"):
        addition = b"\n" + addition
    elif original and not original.endswith(b"\n\n"):
        addition = b"\n" + addition
    path.write_bytes(original + addition)
    return True


def main():
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        print("Usage: scripts/agents_md.py <project-dir>", file=sys.stderr)
        return 2
    project = Path(sys.argv[1])
    if not project.is_dir():
        print(f"{project} is not a folder", file=sys.stderr)
        return 1
    apply(project)
    return 0


if __name__ == "__main__":
    sys.exit(main())
