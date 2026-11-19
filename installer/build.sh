#!/usr/bin/env bash
# Builds the Windows installer for amazon_agent: dist/amazon_agent-Setup-<version>.exe
#
#   installer/build.sh                   build into dist/
#   installer/build.sh --out-dir DIR     build into DIR
#   installer/build.sh --list            only print the files Setup would carry ("repo path<TAB>install path")
#   installer/build.sh --tracked-only    leave out files that are not committed yet (for release builds)
#
# Needs bash, git and makensis 3 (Debian/Ubuntu: sudo apt-get install nsis). Runs on Linux.
# The files come from git: committed files plus new files that .gitignore doesn't exclude, so data/, .env,
# .venv, __pycache__ and tests/ never get in. makensis runs with -WX, so any warning stops the build.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/.." && pwd)"
out_dir="$root/dist"
list_only=0
tracked_only=0

die() { echo "build.sh: $*" >&2; exit 1; }
usage() { sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --out-dir) [ $# -ge 2 ] || die "--out-dir needs a folder"; out_dir="$2"; shift 2 ;;
    --out-dir=*) out_dir="${1#*=}"; shift ;;
    --list) list_only=1; shift ;;
    --tracked-only) tracked_only=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
done

cd "$root"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "$root is not a git checkout (the file list comes from git)."

# Version, from amazon_agent/__init__.py. Windows wants four numbers for the file version.
version="$(sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' amazon_agent/__init__.py)"
[[ "$version" =~ ^[0-9]+(\.[0-9]+){0,3}$ ]] || die "couldn't read a version like 1.2.3 from amazon_agent/__init__.py (found '$version')."
IFS=. read -r -a parts <<< "$version"
while [ "${#parts[@]}" -lt 4 ]; do parts+=(0); done
version4="${parts[0]}.${parts[1]}.${parts[2]}.${parts[3]}"

# Which files go in, and where they go in the install folder ([I-5] in the installer contract).
#   amazon_agent\ (incl. ui\static), scripts\, docs\, data\templates\ (Setup adds missing ones only),
#   config\store_overrides.example.yaml, the top-level files below, the icon and installer\install.ps1.
install_path() {
  case "$1" in
    */__pycache__/*|*.pyc|*.pyo) ;;
    amazon_agent/*|scripts/*|docs/*|data/templates/*) printf '%s' "$1" ;;
    config/store_overrides.example.yaml|README.md|LICENSE|requirements.txt|pyproject.toml|.env.example) printf '%s' "$1" ;;
    agent.bat|"Start amazon_agent.bat"|launch_app.pyw) printf '%s' "$1" ;;
    installer/amazon_agent.ico) printf '%s' "amazon_agent.ico" ;;
    installer/install.ps1) printf '%s' "installer/install.ps1" ;;
  esac
}
required=(
  amazon_agent/__init__.py amazon_agent/__main__.py amazon_agent/cli.py amazon_agent/ui/static/index.html
  scripts/install_windows_task.ps1 config/store_overrides.example.yaml data/templates/product_card.yaml
  README.md LICENSE requirements.txt pyproject.toml .env.example agent.bat "Start amazon_agent.bat" launch_app.pyw
  amazon_agent.ico installer/install.ps1
)

if [ "$tracked_only" = 1 ]; then
  git_args=(ls-files -z --cached)
else
  git_args=(ls-files -z --cached --others --exclude-standard)
fi
declare -A untracked=()
while IFS= read -r -d '' f; do untracked["$f"]=1; done < <(git ls-files -z --others --exclude-standard)

srcs=()
dests=()
declare -A seen=()
new_files=()
while IFS= read -r -d '' f; do
  [ -f "$f" ] || continue                         # deleted in this checkout but not yet in git
  dest="$(install_path "$f")"
  [ -n "$dest" ] || continue
  [ -z "${seen[$dest]:-}" ] || continue
  seen["$dest"]=1
  srcs+=("$f")
  dests+=("$dest")
  if [ -n "${untracked[$f]:-}" ]; then new_files+=("$f"); fi
done < <(git "${git_args[@]}" | sort -z)

missing=()
for r in "${required[@]}"; do
  [ -n "${seen[$r]:-}" ] || missing+=("$r")
done
[ "${#missing[@]}" -eq 0 ] || die "these files are missing (or not added to git): ${missing[*]}"

if [ "$list_only" = 1 ]; then
  for i in "${!srcs[@]}"; do printf '%s\t%s\n' "${srcs[$i]}" "${dests[$i]}"; done
  exit 0
fi

command -v makensis >/dev/null 2>&1 || die "makensis was not found. Install NSIS 3 (Debian/Ubuntu: sudo apt-get install nsis)."
nsis_version="$(makensis -VERSION)"
case "$nsis_version" in v3.*) ;; *) die "NSIS 3 is needed (found $nsis_version)." ;; esac

if [ "${#new_files[@]}" -gt 0 ]; then
  echo "Note: ${#new_files[@]} file(s) not committed yet are included (use --tracked-only to leave them out):"
  printf '  %s\n' "${new_files[@]}"
fi

stage="$(mktemp -d "${TMPDIR:-/tmp}/amazon_agent-stage.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
for i in "${!srcs[@]}"; do
  mkdir -p "$stage/$(dirname "${dests[$i]}")"
  cp "${srcs[$i]}" "$stage/${dests[$i]}"
done
# Same file dates for every build of the same commit (the dates Setup gives the installed files).
epoch="${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || date +%s)}"
export SOURCE_DATE_EPOCH="$epoch"
find "$stage" -exec touch -h -d "@$epoch" {} +

mkdir -p "$out_dir"
out_dir="$(cd "$out_dir" && pwd)"
exe="$out_dir/amazon_agent-Setup-$version.exe"
log="$out_dir/amazon_agent-Setup-$version.nsis.log"
rm -f "$exe" "$exe.sha256"
echo "Building amazon_agent $version Setup with makensis $nsis_version (${#srcs[@]} files)..."
if ! makensis -V4 -WX -INPUTCHARSET UTF8 "-DVERSION=$version" "-DVERSION4=$version4" "-DSTAGE=$stage" \
     "-DOUTFILE=$exe" "$here/amazon_agent.nsi" >"$log" 2>&1; then
  tail -n 40 "$log" >&2
  die "makensis failed. Full output: $log"
fi
[ -s "$exe" ] || die "makensis finished but $exe is missing."

sha="$(sha256sum "$exe" | cut -d' ' -f1)"
printf '%s  %s\n' "$sha" "$(basename "$exe")" > "$exe.sha256"
echo "Built $exe ($(du -h "$exe" | cut -f1))"
echo "SHA-256: $sha"
echo "makensis log: $log"
