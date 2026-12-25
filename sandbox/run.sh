#!/usr/bin/env bash
# One unattended sandbox run of a Baton branch. Run it in the sandbox shell (eval "$(sandbox/harness.sh env)" first,
# gh logged in there). Usage: run.sh [--dry-run] <baton-branch>
#
# Models (OpenRouter free ones; the owner picks, there are no defaults), as provider/model for OpenCode:
#   SANDBOX_MODEL_ORCH SANDBOX_MODEL_IMPL SANDBOX_MODEL_REVIEW SANDBOX_MODEL_OWNER
# Optional: SANDBOX_MODEL_REVIEW2 (second reviewer)  SANDBOX_MODEL_FALLBACK (the owner's answer when a model keeps failing)  SANDBOX_MAX_HOURS (24; free models are rate-limited, so runs are slow)  SANDBOX_WORKDIR (/workspace/baton-pantry)  SANDBOX_RC (/workspace/baton-rc)
set -euo pipefail
# The agents' shells inherit this environment, and a model that prints it sends it to its provider: pass on only what a
# run needs (the sandbox's own variables), never the maintainer's session variables.
if [ -z "${SANDBOX_CLEAN_ENV:-}" ]; then
  pass=()
  for v in PATH HOME TERM LANG LC_ALL TZ TMPDIR GH_CONFIG_DIR GIT_CONFIG_GLOBAL OPENROUTER_API_KEY npm_config_cache npm_config_userconfig \
           $(compgen -v | grep -E '^(SANDBOX_|XDG_)' | grep -v '^SANDBOX_OPENROUTER_API_KEY$' || true); do
    [ -n "${!v+x}" ] && pass+=("$v=${!v}")
  done
  exec env -i SANDBOX_CLEAN_ENV=1 "${pass[@]}" bash "${BASH_SOURCE[0]}" "$@"
fi
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dry=0; [ "${1:-}" = --dry-run ] && { dry=1; shift; }
branch="${1:?usage: run.sh [--dry-run] <baton-branch>}"
work="${SANDBOX_WORKDIR:-/workspace/baton-pantry}" rc="${SANDBOX_RC:-/workspace/baton-rc}" hours="${SANDBOX_MAX_HOURS:-24}"
say() { printf '\n== %s\n' "$*"; }
do_() { if [ "$dry" = 1 ]; then echo "would run: $*"; else "$@"; fi; }

for v in SANDBOX_MODEL_ORCH SANDBOX_MODEL_IMPL SANDBOX_MODEL_REVIEW SANDBOX_MODEL_OWNER; do
  if [ -z "${!v:-}" ]; then
    [ "$dry" = 1 ] && echo "(dry run) $v is unset; a real run refuses to start" || { echo "$v is unset: pick a free OpenRouter model (provider/model) for it" >&2; exit 2; }
  fi
done
if [ "$dry" = 0 ]; then
  case "$(command -v opencode || true)" in "$here"/.tools/*) ;; *) echo "opencode is not the sandbox one: run eval \"\$($here/harness.sh env)\" first" >&2; exit 2 ;; esac
fi
owner="$(gh api user --jq .login 2>/dev/null || true)"; owner="${owner:-<gh-user>}"

say "1. reset: create $owner/baton-pantry from seed/ (stops if it exists)"
do_ python3 "$here/reset.py" --no-evidence --checkout "$work"

say "2. sparse checkout of $branch at $rc (no sandbox/)"
repo="$(git -C "$here" rev-parse --show-toplevel)"
[ ! -e "$rc" ] || do_ git -C "$repo" worktree remove --force "$rc"
do_ git -C "$repo" worktree add --no-checkout --detach "$rc" "$branch"
do_ git -C "$rc" sparse-checkout set --no-cone '/*' '!/sandbox/'
do_ git -C "$rc" checkout

say "3. clone baton-pantry to $work"
[ ! -e "$work/.git" ] && [ -n "$(ls -A "$work" 2>/dev/null)" ] && { echo "$work exists and is not a git clone; move it" >&2; exit 2; }
do_ rm -rf "$work"
do_ gh repo clone "$owner/baton-pantry" "$work"
do_ rm -rf "$here/.run"; do_ mkdir -p "$here/.run"
if [ "$dry" = 0 ]; then
  python3 - "$here/.run/meta.json" "$branch" "$(git -C "$rc" rev-parse HEAD)" "$(sed -n 's/^Contract-Version: //p' "$rc/template/docs/agents/contract.md" 2>/dev/null)" <<'P'
import json, os, sys, time
json.dump({"branch": sys.argv[2], "commit": sys.argv[3], "contract": sys.argv[4], "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "models": {r: os.environ["SANDBOX_MODEL_" + r.upper()] for r in ("orch", "impl", "review", "review2", "owner") if os.environ.get("SANDBOX_MODEL_" + r.upper())}}, open(sys.argv[1], "w"), indent=2)
P
fi

models="implementer ${SANDBOX_MODEL_IMPL:-}, reviewer ${SANDBOX_MODEL_REVIEW:-}${SANDBOX_MODEL_REVIEW2:+, second reviewer $SANDBOX_MODEL_REVIEW2}"
settings="survey_every_merged_tickets 4, max_parallel_implementers 1, watch_stale_minutes 10"   # README, The run
say "4. owner-bot loop (cap ${hours}h): setup, specs A and B, the kill test, ship, report"
bot=0
do_ python3 "$here/owner_bot.py" --repo "$owner/baton-pantry" --checkout "$work" --max-hours "$hours" \
  --orch-model "${SANDBOX_MODEL_ORCH:-}" --owner-model "${SANDBOX_MODEL_OWNER:-}" \
  --first "Read $rc/skills/bt-setup/SKILL.md and set this project up. For your proposal: models $models; settings $settings." \
  --facts "Project: baton-pantry, a public GitHub repo $owner/baton-pantry, cloned at $work. Models to use for the other roles: $models.${SANDBOX_MODEL_FALLBACK:+ If a model keeps failing, switch its role to $SANDBOX_MODEL_FALLBACK.} Settings: $settings." || bot=$?      # a stalled run (exit 3) still gets its evidence saved below

say "5. save evidence"
do_ python3 "$here/reset.py" --evidence-only --checkout "$work"
stamp="$(ls -1 "$here/runs" 2>/dev/null | tail -1 || true)"; stamp="${stamp:-<stamp>}"

say "6. counts"
do_ python3 "$here/grade.py" "$here/runs/$stamp"

say "7. next"
echo "evidence and counts: $here/runs/$stamp/ (counts.json, counts.md)"
echo "the runs-table row goes in $here/README.md; drafted issues in $here/runs/$stamp/issues.md"
echo "next: grading by the sub-agent. This script can't spawn it; give a fresh sub-agent the brief in $here/README.md (section 'Grader brief') and the folder above."
exit "$bot"
