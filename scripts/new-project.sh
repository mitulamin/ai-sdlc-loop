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

  <target-dir> missing   the folder is created, the template and profile are copied,
                         the harness is installed, and git init is run (branch main,
                         nothing committed, no remote).
  <target-dir> empty     same as missing, including git init when the folder is not
                         already a repository.
  <target-dir> has files this product is added alongside what is there. The template
                         is not copied, git init is not run, and a file that is not
                         already this product's is never overwritten. A clash stops
                         the run before the harness writes anything.

Running it again is safe: files already up to date are skipped. Registration is the
drop-in manifest .ai-sdlc/install.json (see REGISTRATION.md). No shared registry is
merged, and AGENTS.md is left untouched when the folder already has files.

--bootstrap: also install START-HERE.md and the always-on Cursor rule. scripts/bootstrap.sh
passes this. --overlay <dir> copies extra files in and never over an existing file. It
does nothing unless given (or AI_SDLC_BOOTSTRAP_OVERLAY is set).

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
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --harness)
      if [ $# -lt 2 ]; then echo "--harness needs a name" >&2; echo >&2; usage >&2; exit 1; fi
      harness="$2"; shift 2 ;;
    --harness=*) harness="${1#--harness=}"; shift ;;
    --bootstrap) with_bootstrap=1; shift ;;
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

if [ -e "$target" ] && [ ! -d "$target" ]; then
  echo "$target exists and is not a folder" >&2
  exit 1
fi

created=""
if [ ! -d "$target" ]; then
  mkdir -p "$target"
  created="yes"
fi
target="$(cd "$target" && pwd -P)"
case "$target/" in
  "$root"/*)
    echo "$target is inside the ai-sdlc-loop checkout itself, so nothing was written. Choose a place outside it." >&2
    if [ -n "$created" ]; then rmdir "$target" 2>/dev/null || true; fi
    exit 1 ;;
esac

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

# git init only for a folder that was missing or empty and has no repository. An existing tree is left alone.
if [ -n "$fresh" ] && [ ! -e "$target/.git" ]; then
  git -C "$target" init -q
  git -C "$target" symbolic-ref HEAD refs/heads/main
  echo "Ran git init in $target (branch main, nothing committed, no remote)."
elif [ -z "$fresh" ] && [ ! -e "$target/.git" ]; then
  echo "$target is not a git repository and it was left that way, because it already had files."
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
