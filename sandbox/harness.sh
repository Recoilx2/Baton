#!/usr/bin/env bash
# Install, remove and activate a coding-agent CLI inside sandbox/ only. Never `npm -g`, never sudo,
# and never touches your own harness installs, config, auth or sessions.
#   harness.sh install <name>     harness.sh remove <name> [--purge]     eval "$(harness.sh env)"
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tools="$here/.tools" home="$here/.home"
cmd="${1:-}" name="${2:-}"
q() { printf "export %s=%q\n" "$1" "$2"; }

# The table: one case per harness. pkg = npm package (installed with --prefix .tools/<name>), bin = its
# command, force = a flag the wrapper in .tools/bin always adds, cfg = config written into .home at
# install, xenv = extra exports for `env` (only for installed harnesses). The key is passed by reference, never printed.
recipe() {
  pkg="" bin="" force=""; cfg() { :; }; xenv() { :; }
  case "$1" in
  opencode) pkg=@opencode/cli bin=opencode force=--standalone      # `--standalone`: never attach to your own background service
    cfg() { mkdir -p "$home/.config/opencode"; echo '{"permissions":[{"action":"question","resource":"*","effect":"deny"}]}' > "$home/.config/opencode/opencode.json"; } ;;   # headless runs refuse the question tool; without it questions come as text the owner bot answers
  codex) pkg=@openai/codex bin=codex
    cfg() { mkdir -p "$home/.codex"; cat > "$home/.codex/config.toml" <<'T'
model_provider = "openrouter"
[model_providers.openrouter]
name = "OpenRouter"
base_url = "https://openrouter.ai/api/v1"
env_key = "OPENROUTER_API_KEY"
wire_api = "responses"
T
    } ;;                                                          # [?] wire_api and free models on OpenRouter: verify on first install
  qwen) pkg=@qwen-code/qwen-code bin=qwen
    cfg() { mkdir -p "$home/.qwen"; echo '{"security":{"auth":{"selectedType":"openai"}}}' > "$home/.qwen/settings.json"; }
    xenv() { echo 'export OPENAI_API_KEY="$SANDBOX_OPENROUTER_API_KEY"'; q OPENAI_BASE_URL https://openrouter.ai/api/v1; } ;;
  cline) pkg=cline bin=cline
    xenv() { q CLINE_DIR "$home/.cline"; q CLINE_DATA_DIR "$home/.cline/data"; q CLINE_TRUST_WORKSPACE 1; } ;;   # then once: cline auth -p openrouter -k "$SANDBOX_OPENROUTER_API_KEY" -m <model> [?]
  crush) pkg=@charmland/crush bin=crush ;;                        # reads OPENROUTER_API_KEY; model choice [?] verify on first install
  *) echo "no sandbox recipe for '$1' (opencode codex qwen cline crush)" >&2; exit 2 ;;
  esac
}
[ "$cmd" = env ] || [ -z "$cmd" ] || recipe "$name"

# Everything a harness or npm would write goes under .home.
isolate() {
  export HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_DATA_HOME="$home/.local/share" XDG_CACHE_HOME="$home/.cache"
  export npm_config_cache="$home/.npm" npm_config_userconfig="$home/.npmrc"
  mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$npm_config_cache"
}

case "$cmd" in
  install)
    isolate
    mkdir -p "$tools/$name" "$tools/bin"
    npm install --prefix "$tools/$name" --no-audit --no-fund "$pkg"
    cfg
    real="$tools/$name/node_modules/.bin/$bin"
    if [ -n "$force" ]; then   # wrapper first on PATH: the flag cannot be forgotten
      printf '#!/usr/bin/env bash\nfor a in "$@"; do [ "$a" = %s ] && exec "%s" "$@"; done\nexec "%s" %s "$@"\n' "$force" "$real" "$real" "$force" > "$tools/bin/$bin"
    else
      printf '#!/usr/bin/env bash\nexec "%s" "$@"\n' "$real" > "$tools/bin/$bin"
    fi
    chmod +x "$tools/bin/$bin"
    echo "installed $name under $tools/$name; now: eval \"\$($0 env)\" in a separate terminal" ;;
  remove)   # only this harness; .home (its config and auth) stays unless --purge
    rm -rf "${tools:?}/$name" "${tools:?}/bin/$bin"
    [ "${3:-}" = --purge ] && rm -rf "${home:?}"
    echo "removed $name${3:+ and $home}" ;;
  env)
    keyfile="${SANDBOX_OPENROUTER_API_KEY_FILE:-/run/secrets/openrouter_test_api_key}"
    if [ -z "${SANDBOX_OPENROUTER_API_KEY:-}" ] && [ ! -r "$keyfile" ]; then
      echo "SANDBOX_OPENROUTER_API_KEY is unset and there is no key file at $keyfile" >&2; exit 1
    fi
    # GitHub and git use the owner's own login and identity; only the harnesses are isolated
    q GH_CONFIG_DIR "${GH_CONFIG_DIR:-$HOME/.config/gh}"; q GIT_CONFIG_GLOBAL "${GIT_CONFIG_GLOBAL:-$HOME/.gitconfig}"
    q PATH "$tools/bin:$PATH"; q HOME "$home"; q XDG_CONFIG_HOME "$home/.config"; q XDG_DATA_HOME "$home/.local/share"
    q XDG_CACHE_HOME "$home/.cache"; q npm_config_cache "$home/.npm"; q npm_config_userconfig "$home/.npmrc"
    # the key is read inside the eval'd line, so its value never appears in this output
    printf 'export SANDBOX_OPENROUTER_API_KEY="${SANDBOX_OPENROUTER_API_KEY:-$(cat %q)}"\n' "$keyfile"
    echo 'export OPENROUTER_API_KEY="$SANDBOX_OPENROUTER_API_KEY"'   # [?] verify on first run: OpenCode's OpenRouter provider reads this name
    for d in "$tools"/*/; do [ -d "$d" ] && [ "$(basename "$d")" != bin ] && { recipe "$(basename "$d")"; xenv; }; done
    mkdir -p "$home" ;;
  *) echo "usage: harness.sh install|remove <name> | env" >&2; exit 2 ;;
esac
