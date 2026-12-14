# Drop-in registration

Two products can be installed into the same project. Each one owns its own files and records them in its own manifest. There is no shared file to merge, so it does not matter which product is installed first, and installing one never rewrites the other.

This is the same convention [aidev-po](https://github.com/mitulamin/aidev-po) ships. A product that follows it can sit beside AI SDLC Loop, and beside aidev-po, without either tool knowing the other's file list in advance.

## The manifest

Each product has one private directory, `.<tool>/`, and writes `.<tool>/install.json`:

```json
{
  "tool": "ai-sdlc",
  "convention": "drop-in-registration/1",
  "harness": "cursor",
  "source": {
    "repo": "https://github.com/mitulamin/ai-sdlc-loop",
    "sha": "the commit that was installed"
  },
  "files": {
    ".cursor/agents/SDLC.md": "sha256 hex of the file bytes",
    ".cursor/rules/ai-sdlc-bootstrap.mdc": "sha256 hex of the file bytes"
  }
}
```

| Field | Meaning |
| --- | --- |
| `tool` | Stable id. The directory is `.<tool>/`. This product's id is `ai-sdlc`, so the manifest is `.ai-sdlc/install.json`. aidev-po's id is `aidev-po`, so its manifest is `.aidev-po/install.json`. |
| `convention` | `drop-in-registration/1`. A different value is not this convention. |
| `harness` | The coding harness the paths were written for, such as `cursor`. |
| `source.repo` | The product's git URL. |
| `source.sha` | The commit that was installed. |
| `files` | Every path this product owns, relative to the project root, mapped to the SHA-256 of the bytes it wrote. The manifest does not list itself. |

Paths use forward slashes and stay inside the project. The hash is the hex SHA-256 of the file's exact bytes.

## Asking before it writes

If the folder already has files, the installer asks `There are files in <dir>. Are you sure you want me to work in this folder? [y/N]` before it writes anything. No leaves the folder untouched. A run that is not a terminal, or that is driven by arguments or `AI_SDLC_BOOTSTRAP_LOCATION` and `AI_SDLC_BOOTSTRAP_NAME`, does not guess: pass `--yes` or set `AI_SDLC_BOOTSTRAP_YES=1`.

If the folder is not already a Git repository, it asks `This folder isn't a Git repository. Initialise one? [Y/n]`. The default is yes, including when there is no terminal and neither `--git-init` nor `--no-git-init` was passed. `--no-git-init` or `AI_SDLC_BOOTSTRAP_GIT_INIT=0` leaves it as a plain folder. An existing repository is not initialised again.

If a later run finds that you edited a file this product installed, it stops before writing. It says it detected local edits to its own files, lists each edited path, and says it halted rather than overwrite them. Nothing is written on that run.

## What an installer does

1. Tell three targets apart. **Missing**: the path does not exist; create the directory, install, and run `git init` (branch `main`, no commit, no remote). **Empty**: the directory has no entries; install and run `git init` if it is not already a repository. **Existing**: the directory has files; add this product's files and do not run `git init`.
2. Write only this product's files. Skills, agents, commands and rules go where the harness reads them. Private scripts and data go in `.<tool>/`.
3. Refuse a path that already exists unless it is already this product's. Same bytes: skip. Bytes whose hash is still the one in this product's manifest: update (an upgrade). Anything else, including another product's file and a file someone has edited: stop before writing anything, and name the path. If another manifest lists the path, name that product.
4. Running the installer again changes nothing when every owned file is already up to date.
5. A path that was in this product's manifest, is not in the new install, and is still unedited (the hash matches) is removed. A file that was edited is left in place.
6. Do not rewrite a file this product does not own. `AGENTS.md` is shared. Add this product's marked sections when they are missing, and leave every other byte as it is. Leave another product's `.<tool>/` directory, another product's rule, MCP configuration, hooks, and editor settings unchanged.

## AGENTS.md

Bootstrapping is additive on the project's `AGENTS.md` ([agents.md](https://agents.md)). Each tool owns sections wrapped in HTML comments:

```html
<!-- ai-sdlc-loop:begin role -->
...
<!-- ai-sdlc-loop:end role -->
```

The tool ids are `aidev-discovery`, `aidev-po` and `ai-sdlc-loop`. When `AGENTS.md` does not exist, this product creates it with its sections. When it exists, this product finds its sections by their begin markers and appends only the missing ones. It does not edit, reorder or remove text outside its own markers, and it does not duplicate a section. Running it again changes nothing.

The role section states the routing: aidev-discovery leads discovery; aidev-po (agent `po`) leads product definition and specs; ai-sdlc-loop (agent `SDLC`) leads plan, build, test and ship. The always-on Cursor rule follows that routing.

aidev-po detects this product in two ways, and both remain valid. The legacy way is the `.ai-sdlc/` directory, `.cursor/rules/ai-sdlc-bootstrap.mdc`, or the provenance comment `<!-- Installed from ai-sdlc-loop` in an agent file. The convention way is `.ai-sdlc/install.json` with `"tool": "ai-sdlc"`.

## Names

A harness discovers agents and skills by file name, in a shared directory such as `.cursor/agents/` and `.cursor/skills/`. Two products must not use the same file name. The installer does not rename on collision: it stops and names the file, and writes nothing. Renaming in place would break the links inside the product. Pick names that are already specific to the product. aidev-po installs its learn agents as `po-learn-producer` and `po-learn-reviewer` so they do not occupy this product's `learn-producer` and `learn-reviewer`.

## Extension point

`scripts/new-project.sh --overlay <dir>` (or `AI_SDLC_BOOTSTRAP_OVERLAY`) copies extra files into the project. It does nothing unless you pass a directory. An overlay file is owned like any other file this product writes: it is listed in the manifest, it is not written over an existing file, and a later install without the overlay removes it if it is still unedited.
