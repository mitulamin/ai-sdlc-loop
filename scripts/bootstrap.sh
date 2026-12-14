#!/usr/bin/env bash
# The goal is to hand you over to a Cursor agent that understands what's going on and can
# handhold you from there, so you never feel unassisted. Bootstrap only gives Cursor a leg up
# into a full SDLC that protects you.
#
# Bootstrap: install this product into a project for Cursor. Run it from inside your checkout of
# ai-sdlc-loop. It asks where the project is (or should be) and what to call it. A project that
# does not exist yet is created with a plain git init. A project that already has files, such as
# one set up with aidev-po, gets this product added alongside, and nothing already there is changed.
# Running it again changes nothing.
#
# Before you start, you need:
#   - Python 3 (this script checks for it and does not install it)
#   - Git (this script checks for it and does not install it)
#   - cURL, only if you download ai-sdlc-loop with curl instead of git clone
#   - Cursor, signed in. If its cursor command is missing, you are told how to open the folder
#
# To skip the questions, set AI_SDLC_BOOTSTRAP_LOCATION to home, documents, parent or the full
# path of an existing folder, and AI_SDLC_BOOTSTRAP_NAME to the project's folder name.
# A folder that already has files needs --yes or AI_SDLC_BOOTSTRAP_YES=1 when you are not
# answering in a terminal. Git init defaults to yes; --no-git-init or AI_SDLC_BOOTSTRAP_GIT_INIT=0
# leaves a non-repository as it is.
set -euo pipefail

script="${BASH_SOURCE[0]}"
case "$script" in
  */*) root="$(cd "${script%/*}/.." && pwd -P)" ;;
  *) root="$(cd .. && pwd -P)" ;;
esac
use_page="https://mitulamin.github.io/ai-sdlc-loop/use.html"
default_name="my-project"

stop() {
  printf '%s\n' "$@" >&2
  exit 1
}

opt_yes=0
opt_git=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help)
      cat <<EOT
Usage: ./scripts/bootstrap.sh [--yes] [--git-init | --no-git-init]

Run it from inside your checkout of ai-sdlc-loop. It asks where the project is
or should be (your home folder, your Documents folder, or the folder next to
this one) and what to call it, then installs this product for Cursor: the solo
template when the folder is new or empty, SDLC, agents, skills and
/sdlc-* commands in .cursor/, an always-on Cursor rule, and a START-HERE.md brief.
AGENTS.md is additive: this product's marked sections are added, and every other
line already in the file stays as it is.

If the folder does not exist it is created. If it already has files, you are
asked "There are files in <dir>. Are you sure you want me to work in this folder?
[y/N]" before anything is written. No writes nothing. Without a terminal, pass
--yes or set AI_SDLC_BOOTSTRAP_YES=1; otherwise the run stops and writes nothing.

If the folder is not already a Git repository, you are asked "This folder isn't
a Git repository. Initialise one? [Y/n]". The default answer is yes. Without a
terminal the same default applies: git init runs (branch main, nothing committed,
no remote) unless you pass --no-git-init or set AI_SDLC_BOOTSTRAP_GIT_INIT=0.
--git-init asks for that default explicitly. An existing repository is left alone.

Nothing already there is overwritten. Run it again, with --yes when the folder
has files, and nothing changes if your files of ours are unedited. An edited file
of ours stops the run and writes nothing. Registration is the drop-in manifest
.ai-sdlc/install.json. It never puts the project inside this checkout, does not
create a GitHub repository, add a remote or sign you up for anything, and opens
Cursor if the cursor command is available. Bootstrap sets up Cursor only.

You need Python 3 and Git. It does not install them.

To skip the place and name questions, set AI_SDLC_BOOTSTRAP_LOCATION to home,
documents, parent or the full path of an existing folder, and
AI_SDLC_BOOTSTRAP_NAME to the project's folder name.

Teams and larger organisations: use scripts/new-project.sh instead.
Guide: $use_page
EOT
      exit 0 ;;
    --yes) opt_yes=1; shift ;;
    --git-init)
      if [ "$opt_git" = no ]; then stop "Use only one of --git-init and --no-git-init."; fi
      opt_git=yes; shift ;;
    --no-git-init)
      if [ "$opt_git" = yes ]; then stop "Use only one of --git-init and --no-git-init."; fi
      opt_git=no; shift ;;
    *) stop "Unknown option: $1. Run ./scripts/bootstrap.sh --help." ;;
  esac
done

case "${AI_SDLC_BOOTSTRAP_YES:-}" in
  1|yes|true|YES|Yes) opt_yes=1 ;;
esac
case "${AI_SDLC_BOOTSTRAP_GIT_INIT:-}" in
  "") ;;
  1|yes|true|YES|Yes)
    if [ "$opt_git" = no ]; then stop "AI_SDLC_BOOTSTRAP_GIT_INIT conflicts with --no-git-init."; fi
    opt_git=yes ;;
  0|no|false|NO|No)
    if [ "$opt_git" = yes ]; then stop "AI_SDLC_BOOTSTRAP_GIT_INIT conflicts with --git-init."; fi
    opt_git=no ;;
  *) stop "AI_SDLC_BOOTSTRAP_GIT_INIT must be 1 or 0." ;;
esac

command -v git >/dev/null 2>&1 || stop \
  "Git is not installed, and this setup needs it to keep a history of your project." \
  "Install git from https://git-scm.com/downloads, then run this again."
command -v python3 >/dev/null 2>&1 || stop \
  "Python 3 is not installed, and this setup needs it to copy the project files." \
  "Install it from https://www.python.org/downloads/, then run this again."

resolve_dir() { (cd "$1" 2>/dev/null && pwd -P); }

inside_checkout() {
  case "$1/" in
    "$root"/*) return 0 ;;
  esac
  return 1
}

ask() {
  printf '%s ' "$1"
  if ! IFS= read -r answer; then
    echo
    stop "I did not get an answer, so I have stopped without changing anything." \
      "Run it again in a terminal, or set AI_SDLC_BOOTSTRAP_LOCATION and AI_SDLC_BOOTSTRAP_NAME (see --help)."
  fi
}

in_use() {
  [ -e "$1" ] && { [ ! -d "$1" ] || [ -n "$(ls -A "$1")" ]; }
}

home_dir=""
if [ -n "${HOME:-}" ] && [ -d "$HOME" ]; then home_dir="$(resolve_dir "$HOME")"; fi
docs_dir=""
if [ -n "$home_dir" ] && [ -d "$home_dir/Documents" ]; then docs_dir="$(resolve_dir "$home_dir/Documents")"; fi
parent_dir="$(resolve_dir "$root/..")"

location=""
if [ -n "${AI_SDLC_BOOTSTRAP_LOCATION:-}" ]; then
  want="$AI_SDLC_BOOTSTRAP_LOCATION"
  case "$want" in
    home) location="$home_dir" ;;
    documents) location="$docs_dir" ;;
    parent) location="$parent_dir" ;;
    /*) location="$(resolve_dir "$want" || true)" ;;
    *) stop "AI_SDLC_BOOTSTRAP_LOCATION must be home, documents, parent or the full path of an existing folder." ;;
  esac
  [ -n "$location" ] || stop "I cannot find the folder for AI_SDLC_BOOTSTRAP_LOCATION=$want, so I have not changed anything."
  if inside_checkout "$location"; then
    stop "That place is inside the ai-sdlc-loop folder itself, so I have not changed anything." \
      "Choose a place outside it."
  fi
else
  labels=()
  places=()
  if [ -n "$home_dir" ]; then labels+=("Your home folder"); places+=("$home_dir"); fi
  if [ -n "$docs_dir" ]; then labels+=("Your Documents folder"); places+=("$docs_dir"); fi
  labels+=("The folder next to this download (one level up)")
  places+=("$parent_dir")
  while true; do
    echo
    echo "Where would you like the project to be put?"
    for i in "${!places[@]}"; do
      printf '  %d) %s\n     %s\n' "$((i + 1))" "${labels[$i]}" "${places[$i]}"
    done
    if [ -z "$docs_dir" ]; then echo "  (There is no Documents folder here, so it is not on the list.)"; fi
    ask "Type a number and press Enter:"
    if [[ "$answer" =~ ^[0-9]+$ ]] && [ "$answer" -ge 1 ] && [ "$answer" -le "${#places[@]}" ]; then
      location="${places[$((answer - 1))]}"
      if inside_checkout "$location"; then
        echo "That place is inside the ai-sdlc-loop folder itself, and a project cannot go there. Please pick another."
        continue
      fi
      break
    fi
    echo "Please type one of the numbers above."
  done
fi

valid_name='^[A-Za-z0-9][A-Za-z0-9._-]*$'
explain_name="Please use letters, numbers, dashes or underscores, with no spaces, starting with a letter or number."
name=""
if [ -n "${AI_SDLC_BOOTSTRAP_NAME:-}" ]; then
  name="$AI_SDLC_BOOTSTRAP_NAME"
  [[ "$name" =~ $valid_name ]] || stop "AI_SDLC_BOOTSTRAP_NAME is not a good folder name. $explain_name"
  if [ -e "$location/$name" ] && [ ! -d "$location/$name" ]; then
    stop "$location/$name already exists and is not a folder, so I have not changed anything."
  fi
else
  suggestion="$default_name"
  n=2
  while in_use "$location/$suggestion"; do
    suggestion="$default_name-$n"
    n=$((n + 1))
  done
  while true; do
    echo
    ask "What would you like to call your project? It becomes the folder's name. [$suggestion]"
    name="${answer:-$suggestion}"
    if ! [[ "$name" =~ $valid_name ]]; then
      echo "$explain_name"
      continue
    fi
    if [ -e "$location/$name" ] && [ ! -d "$location/$name" ]; then
      echo "A file called $name already exists in $location, so I will not replace it. Please choose another name."
      continue
    fi
    break
  done
fi
target="$location/$name"

if [ ! -e "$target" ]; then
  state="missing"
elif [ ! -d "$target" ]; then
  stop "$target already exists and is not a folder, so I have not changed anything."
elif [ -z "$(ls -A "$target")" ]; then
  state="empty"
else
  state="existing"
fi

# Env vars or no terminal: do not guess. A folder with files needs an explicit yes.
driven=0
if [ -n "${AI_SDLC_BOOTSTRAP_LOCATION:-}" ] || [ -n "${AI_SDLC_BOOTSTRAP_NAME:-}" ] || [ ! -t 0 ]; then
  driven=1
fi
if [ "$state" = existing ] && [ "$opt_yes" != 1 ]; then
  if [ "$driven" = 1 ]; then
    stop "There are files in $target. Re-run with --yes or AI_SDLC_BOOTSTRAP_YES=1 to install into this folder. Nothing was written."
  fi
  echo
  ask "There are files in $target. Are you sure you want me to work in this folder? [y/N]"
  case "$answer" in
    y|Y|yes|YES|Yes) opt_yes=1 ;;
    *) echo "Stopped without changing anything."; exit 0 ;;
  esac
fi

if [ ! -e "$target/.git" ] && [ -z "$opt_git" ]; then
  if [ "$driven" = 1 ]; then
    opt_git=yes
  else
    echo
    ask "This folder isn't a Git repository. Initialise one? [Y/n]"
    case "$answer" in
      n|N|no|NO|No) opt_git=no ;;
      *) opt_git=yes ;;
    esac
  fi
fi

project_args=(--harness cursor --bootstrap)
if [ "$opt_yes" = 1 ]; then project_args+=(--yes); fi
if [ "$opt_git" = yes ]; then project_args+=(--git-init); fi
if [ "$opt_git" = no ]; then project_args+=(--no-git-init); fi
project_args+=("$target" solo)
if ! out="$(bash "$root/scripts/new-project.sh" "${project_args[@]}")"; then
  printf '%s\n' "$out" >&2
  stop "" "Setup stopped before it finished. The messages above say why."
fi
printf '%s\n' "$out" | grep -v '^Next:' || true
cd "$target"

# The first-time note is part of a new project's AGENTS.md. An existing project keeps its own.
if [ "$state" = missing ] || [ "$state" = empty ]; then
  python3 - "$root/template/bootstrap/first-time-note.md" AGENTS.md <<'PY'
import sys
note = open(sys.argv[1], encoding="utf-8").read().strip()
text = open(sys.argv[2], encoding="utf-8").read()
if note.splitlines()[0] in text:
    raise SystemExit(0)
head, sep, rest = text.partition("\n")
quoted = "\n".join("> " + line if line else ">" for line in note.splitlines())
open(sys.argv[2], "w", encoding="utf-8").write(head + sep + "\n" + quoted + "\n" + rest)
PY
fi

# new-project.sh has already run git init for a new folder. Do not create a repository for a
# folder that already had files, and do not move a repository that has commits.
if [ -e .git ] && ! git rev-parse --verify -q HEAD >/dev/null 2>&1; then
  current="$(git symbolic-ref --short HEAD 2>/dev/null || true)"
  if [ "$current" != "main" ]; then
    git symbolic-ref HEAD refs/heads/main
  fi
fi

echo
if [ "$state" = existing ]; then
  echo "AI SDLC Loop is added to $target. Files that were already there were left as they are."
else
  echo "Your project is ready in $target."
  if [ -e .git ]; then
    echo "It is a local git repository with nothing committed yet, and nothing was sent anywhere. The agent will make the first commit with you."
  fi
fi
if command -v cursor >/dev/null 2>&1 && cursor "$target" >/dev/null 2>&1; then
  echo "Opening Cursor. Open the agent chat and say what you want to build."
else
  echo "Next: open the folder $target in Cursor (File, then Open Folder), open the agent chat, and say what you want to build."
  echo "The agent will read START-HERE.md on its own."
fi
