#!/bin/sh
# Deep Insight: optional terminal setup (SPEC-DI-08 6A.6, D8).
#
# Writes one file, ~/.local/bin/deep-insight: a small script that reads Claude Code's
# plugins/installed_plugins.json (under CLAUDE_CONFIG_DIR, or ~/.claude) each time it runs, finds the
# Deep Insight version installed now, and runs that version's bin/deep-insight. So it follows every
# plugin update without being run again. It is never a symlink into the plugin cache, which would stay
# pinned to one version. Running this again rewrites the same file. It never edits a shell startup
# file; if ~/.local/bin isn't on your PATH it prints the line to add.
set -eu

bin_dir="$HOME/.local/bin"
target="$bin_dir/deep-insight"
marker='deep-insight terminal shim (install-terminal-shim.sh)'

refuse() {
    echo "deep-insight: $1" >&2
    exit 1
}

case "${HOME:-}" in
    /*) ;;
    *) refuse "HOME isn't set to an absolute path, so there's no ~/.local/bin to write to." ;;
esac
home_real=$(CDPATH= cd -P -- "$HOME" && pwd) || refuse "can't open your home folder $HOME."

# Every write stays inside $HOME/.local/bin: a symlinked ~/.local or ~/.local/bin could send it
# anywhere, so either one is refused rather than followed (review r7.3 P2).
for dir in "$HOME/.local" "$bin_dir"; do
    if [ -h "$dir" ]; then
        refuse "$dir is a symlink; this script only writes into a real ~/.local/bin. Replace the link with a folder, then run this again."
    fi
    if [ -e "$dir" ] && [ ! -d "$dir" ]; then
        refuse "$dir exists and isn't a folder; move it aside, then run this again."
    fi
    if [ ! -d "$dir" ]; then
        mkdir -- "$dir"
    fi
done
bin_real=$(CDPATH= cd -P -- "$bin_dir" && pwd) || refuse "can't open $bin_dir."
if [ "$bin_real" != "$home_real/.local/bin" ]; then
    refuse "$bin_dir resolves to $bin_real, outside your home folder's .local/bin; nothing was written."
fi

if [ -h "$target" ]; then
    echo "Replacing the symlink at $target (it pointed at $(readlink "$target"))."
    rm -f "$target"
elif [ -e "$target" ] && { [ ! -f "$target" ] || ! grep -qF "$marker" "$target"; }; then
    refuse "$target exists and isn't this shim; move it aside, then run this again."
fi

# A new file only this run can have made (mktemp creates it exclusively, in the checked folder),
# moved over the checked destination; a planted temp name or symlink is never written through.
tmp=$(mktemp "$bin_dir/.deep-insight.XXXXXX") || refuse "can't create a temporary file in $bin_dir."
trap 'rm -f "$tmp"' EXIT
cat > "$tmp" <<'SHIM'
#!/bin/sh
# deep-insight terminal shim (install-terminal-shim.sh)
# Runs the Deep Insight plugin version Claude Code has installed now, so it follows every update.
cfg="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
root=$(python3 -I -B -c '
import json, os, sys
try:
    plugins = json.load(open(sys.argv[1], encoding="utf-8")).get("plugins", {})
except Exception:
    sys.exit(0)
key = next((k for k in plugins if k.startswith("deep-insight@")), None)
entries = [e for e in (plugins.get(key) or []) if isinstance(e, dict)] if key else []
entry = next((e for e in entries if e.get("scope") == "user"), entries[0] if entries else {})
path = entry.get("installPath") or ""
if path and os.access(os.path.join(path, "bin", "deep-insight"), os.X_OK):
    print(path)
' "$cfg/plugins/installed_plugins.json" 2>/dev/null) || root=
if [ -z "$root" ]; then
    echo "Deep Insight isn't installed; run \`claude plugin install deep-insight@deep-insight\`" >&2
    exit 4
fi
exec "$root/bin/deep-insight" "$@"
SHIM
chmod 755 "$tmp"
mv -f "$tmp" "$target"
trap - EXIT
echo "Wrote $target. It runs whichever Deep Insight version Claude Code has installed."

case ":${PATH:-}:" in
    *":$bin_dir:"*)
        found=$(command -v deep-insight 2>/dev/null || true)
        if [ -n "$found" ] && [ "$found" != "$target" ]; then
            echo "Note: $found comes first on your PATH, so \`deep-insight\` runs that one. Remove it, or call $target by its full path."
        fi
        ;;
    *)
        echo "$bin_dir isn't on your PATH, so your terminal won't find deep-insight yet. To add it (this script doesn't edit your shell files), run:"
        echo "  echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.zprofile"
        echo "then open a new Terminal window."
        ;;
esac
echo "Check it: deep-insight --version"
