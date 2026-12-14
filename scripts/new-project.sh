#!/usr/bin/env bash
# Create a new project from template/ with a profile applied, and optionally a harness layout.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
profiles_dir="$root/template/profiles"
installer="$root/scripts/install-harness.py"
default_profile="solo"
default_harness="none"
use_page="https://mitulamin.github.io/ai-sdlc-loop/use.html"

usage() {
  cat <<EOF
Usage: scripts/new-project.sh [--harness <name>] [--bootstrap] [--overlay <dir>] <target-dir> [profile]

Installs this product into <target-dir>. Nothing is written outside <target-dir>.

  <target-dir> missing   the folder is created and the template and profile are copied.
  <target-dir> empty     the template and profile are copied.
  <target-dir> has files this product is added alongside what is there. The template
                         is not copied. In a terminal you are asked first; the default
                         answer is no. Without a terminal, pass --yes or set
                         AI_SDLC_BOOTSTRAP_YES=1. Otherwise nothing is written.

A folder that is not already a Git repository is initialised (branch main, no commit,
no remote) unless you pass --no-git-init. That is the default for a non-interactive
run, and the interactive question defaults to yes. --git-init asks for the same
default explicitly. An existing repository is left alone.

Running it again is safe: files already up to date are skipped. A file of ours that
you have edited stops the run before anything is written. Registration is the drop-in
manifest .ai-sdlc/install.json (see REGISTRATION.md). No shared registry is merged,
and AGENTS.md keeps every existing line. This product's marked sections are
appended when they are missing, and a second run adds nothing.

--bootstrap: also install START-HERE.md and the always-on Cursor rule. scripts/bootstrap.sh
passes this. --overlay <dir> copies extra files in and never over an existing file. It
does nothing unless given (or AI_SDLC_BOOTSTRAP_OVERLAY is set). Coding-tool install
from this script stays on the harnesses already listed below. Cursor is what bootstrap
sets up.

Profiles (default: $default_profile):
EOF
  for p in "$profiles_dir"/*/; do
    name="$(basename "$p")"
    printf '  %-16s %s\n' "$name" "$(head -n 1 "$p/profile.txt" 2>/dev/null)"
  done
  cat <<EOF

Harnesses (default: $default_harness; layouts in data/harnesses.json):
EOF
  printf '  %-16s %s\n' "none" "No harness files: the template and profile only."
  if command -v python3 >/dev/null 2>&1; then
    python3 "$installer" --list | while IFS=$'\t' read -r id name; do
      printf '  %-16s %s\n' "$id" "$name"
    done
  else
    echo "  (install python3 to list and use the harnesses)"
  fi
  cat <<EOF

Guide: $use_page
EOF
}

harness="$default_harness"
with_bootstrap=0
overlay_dir=""
confirmed=0
git_choice=""
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --harness)
      if [ $# -lt 2 ]; then echo "--harness needs a name" >&2; echo >&2; usage >&2; exit 1; fi
      harness="$2"; shift 2 ;;
    --harness=*) harness="${1#--harness=}"; shift ;;
    --bootstrap) with_bootstrap=1; shift ;;
    --yes) confirmed=1; shift ;;
    --git-init)
      if [ "$git_choice" = no ]; then echo "Use only one of --git-init and --no-git-init." >&2; exit 1; fi
      git_choice=yes; shift ;;
    --no-git-init)
      if [ "$git_choice" = yes ]; then echo "Use only one of --git-init and --no-git-init." >&2; exit 1; fi
      git_choice=no; shift ;;
    --overlay)
      if [ $# -lt 2 ]; then echo "--overlay needs a folder" >&2; echo >&2; usage >&2; exit 1; fi
      overlay_dir="$2"; shift 2 ;;
    --overlay=*) overlay_dir="${1#--overlay=}"; shift ;;
    --) shift; args+=("$@"); break ;;
    -*) echo "Unknown option: $1" >&2; echo >&2; usage >&2; exit 1 ;;
    *) args+=("$1"); shift ;;
  esac
done
set -- ${args[@]+"${args[@]}"}

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
  usage >&2
  exit 1
fi

target="$1"
profile="${2:-$default_profile}"

if ! [[ "$profile" =~ ^[a-z0-9-]+$ ]] || [ ! -f "$profiles_dir/$profile/profile.txt" ]; then
  echo "Unknown profile: $profile" >&2
  echo >&2
  usage >&2
  exit 1
fi

if [ "$harness" != "none" ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo "The $harness harness needs python3." >&2
    exit 1
  fi
  if ! [[ "$harness" =~ ^[a-z0-9-]+$ ]] || ! python3 "$installer" --validate "$harness"; then
    echo "Unknown harness: $harness" >&2
    echo >&2
    usage >&2
    exit 1
  fi
fi

case "${AI_SDLC_BOOTSTRAP_YES:-}" in
  1|yes|true|YES|Yes) confirmed=1 ;;
esac
case "${AI_SDLC_BOOTSTRAP_GIT_INIT:-}" in
  "") ;;
  1|yes|true|YES|Yes)
    if [ "$git_choice" = no ]; then echo "AI_SDLC_BOOTSTRAP_GIT_INIT conflicts with --no-git-init." >&2; exit 1; fi
    git_choice=yes ;;
  0|no|false|NO|No)
    if [ "$git_choice" = yes ]; then echo "AI_SDLC_BOOTSTRAP_GIT_INIT conflicts with --git-init." >&2; exit 1; fi
    git_choice=no ;;
  *) echo "AI_SDLC_BOOTSTRAP_GIT_INIT must be 1 or 0." >&2; exit 1 ;;
esac

if [ -e "$target" ] && [ ! -d "$target" ]; then
  echo "$target exists and is not a folder" >&2
  exit 1
fi

# Resolve the absolute path before creating anything, so a refusal writes nothing.
if [ -d "$target" ]; then
  target="$(cd "$target" && pwd -P)"
else
  parent="$(dirname "$target")"
  base="$(basename "$target")"
  missing_parents=""
  while [ ! -d "$parent" ]; do
    missing_parents="/$(basename "$parent")$missing_parents"
    next="$(dirname "$parent")"
    if [ "$next" = "$parent" ]; then
      echo "Cannot resolve $target, so nothing was written." >&2
      exit 1
    fi
    parent="$next"
  done
  target="$(cd "$parent" && pwd -P)$missing_parents/$base"
fi
case "$target/" in
  "$root"/*)
    echo "$target is inside the ai-sdlc-loop checkout itself, so nothing was written. Choose a place outside it." >&2
    exit 1 ;;
esac

nonempty=0
if [ -d "$target" ] && [ -n "$(ls -A "$target")" ]; then nonempty=1; fi
if [ "$nonempty" = 1 ] && [ "$confirmed" != 1 ]; then
  if [ -t 0 ]; then
    printf 'There are files in %s. Are you sure you want me to work in this folder? [y/N] ' "$target"
    if ! IFS= read -r answer; then
      echo
      echo "Stopped without changing anything."
      exit 0
    fi
    case "$answer" in
      y|Y|yes|YES|Yes) ;;
      *) echo "Stopped without changing anything."; exit 0 ;;
    esac
  else
    echo "There are files in $target. Re-run with --yes or AI_SDLC_BOOTSTRAP_YES=1 to install into this folder. Nothing was written." >&2
    exit 1
  fi
fi

# Default for a folder that is not a repository: initialise. Interactive [Y/n], non-interactive yes.
do_git=0
if [ ! -e "$target/.git" ]; then
  if [ "$git_choice" = yes ]; then
    do_git=1
  elif [ "$git_choice" = no ]; then
    do_git=0
  elif [ -t 0 ]; then
    printf "This folder isn't a Git repository. Initialise one? [Y/n] "
    if ! IFS= read -r answer; then
      echo
      answer=""
    fi
    case "$answer" in
      n|N|no|NO|No) do_git=0 ;;
      *) do_git=1 ;;
    esac
  else
    do_git=1
  fi
fi

created=""
if [ ! -d "$target" ]; then
  mkdir -p "$target"
  created="yes"
fi

fresh=""
if [ -z "$(ls -A "$target")" ]; then fresh="yes"; fi

# The template and profile are the new-project case. An existing tree keeps its own files.
if [ -n "$fresh" ]; then
  find "$root/template" -mindepth 1 -maxdepth 1 ! -name profiles ! -name bootstrap -exec cp -a {} "$target/" \;

  omit="$profiles_dir/$profile/omit"
  if [ -f "$omit" ]; then
    while IFS= read -r path || [ -n "$path" ]; do
      case "$path" in
        ""|\#*) continue ;;
        /*|*..*) echo "Bad omit path in $profile profile: $path" >&2; exit 1 ;;
      esac
      rm -rf "${target:?}/$path"
    done < "$omit"
  fi

  overlay="$profiles_dir/$profile/overlay"
  if [ -d "$overlay" ]; then
    cp -a "$overlay/." "$target/"
  fi

  grep -rlF '@PROFILE@' "$target" 2>/dev/null | while IFS= read -r f; do
    sed -i.bak "s/@PROFILE@/$profile/g" "$f" && rm -f "$f.bak"
  done
fi

install_args=("$target" "$harness")
if [ "$with_bootstrap" = 1 ]; then install_args+=(--bootstrap); fi
if [ -n "$overlay_dir" ]; then install_args+=(--overlay "$overlay_dir"); fi
if [ "$harness" != "none" ]; then
  if ! python3 "$installer" "${install_args[@]}"; then
    if [ -n "$created" ]; then
      find "$target" -mindepth 1 -delete 2>/dev/null || true
      rmdir "$target" 2>/dev/null || true
    fi
    exit 1
  fi
fi

if ! python3 "$root/scripts/agents_md.py" "$target"; then
  echo "Could not add this product's AGENTS.md sections. Existing text was left as it was." >&2
  exit 1
fi

if [ "$do_git" = 1 ] && [ ! -e "$target/.git" ]; then
  git -C "$target" init -q
  git -C "$target" symbolic-ref HEAD refs/heads/main
  echo "Ran git init in $target (branch main, nothing committed, no remote)."
elif [ ! -e "$target/.git" ]; then
  echo "Left $target without a Git repository."
fi

if [ -n "$fresh" ]; then
  if [ "$harness" = "none" ]; then
    echo "Created $target from template/ with the $profile profile."
  else
    echo "Created $target from template/ with the $profile profile and the $harness harness."
  fi
else
  echo "Added AI SDLC Loop to $target alongside what is already there ($harness harness). Files already there were left unchanged."
fi
echo "Next: edit AGENTS.md, read PROCESS.md, then start your first loop. Guide: $use_page"
