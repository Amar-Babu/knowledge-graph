#!/usr/bin/env bash
# kb_transport.sh — move KB exports between local and a remote target.
#
# Supports two transport schemes (chosen per user's install):
#   * local filesystem paths  (e.g. /Volumes/team/kb/me.cypher, ~/Dropbox/team/)
#   * AWS S3 URIs             (s3://team-kb/me.cypher)
#
# Usage:
#   kb_transport.sh push <LOCAL_FILE> <TARGET>
#   kb_transport.sh pull <TARGET> <LOCAL_FILE>
#
# Target forms understood:
#   s3://bucket/key/path.cypher         → aws s3 cp (requires aws CLI + creds)
#   /abs/path or ~/path or rel/path     → cp (directories auto-created)
#
# Exit codes:
#   0 success
#   2 usage error (bad args)
#   3 missing dependency (aws CLI)
#   4 source/target missing or unwritable
#   5 transfer failed

set -u

MODE="${1:-}"; SRC="${2:-}"; DST="${3:-}"

usage() {
    cat <<'EOF'
Usage:
  kb_transport.sh push <LOCAL_FILE> <TARGET>
  kb_transport.sh pull <TARGET> <LOCAL_FILE>

TARGET:
  s3://bucket/key/file.cypher         → AWS S3 (needs aws CLI + creds)
  /path/file.cypher or ~/path/...     → local filesystem (directory auto-created)

Examples:
  kb_transport.sh push shared/my.cypher s3://team-kb/me.cypher
  kb_transport.sh pull s3://team-kb/jane.cypher shared/jane.cypher
  kb_transport.sh push shared/my.cypher /Volumes/shared/kb/me.cypher
EOF
}

die() { local code="${2:-5}"; echo "✗ $1" >&2; exit "$code"; }

# Detect scheme of a path: s3|local
scheme_of() {
    case "$1" in
        s3://*) echo "s3" ;;
        *)      echo "local" ;;
    esac
}

# Normalise a local path: expand ~ without leaking sub-shell
expand_local() {
    # shellcheck disable=SC2086
    eval "echo $1"
}

ensure_aws() {
    command -v aws >/dev/null 2>&1 || die "aws CLI not installed — brew install awscli (or skip S3 targets)" 3
    aws sts get-caller-identity >/dev/null 2>&1 \
        || die "aws credentials not configured — run 'aws configure' or set AWS_PROFILE" 3
}

push_file() {
    local file="$1" target="$2"
    [ -f "$file" ] || die "source file not found: $file" 4

    local size
    size=$(stat -f%z "$file" 2>/dev/null || stat -c%s "$file" 2>/dev/null || echo "?")

    case "$(scheme_of "$target")" in
        s3)
            ensure_aws
            echo "→ pushing $file ($size bytes) to $target"
            aws s3 cp "$file" "$target" --only-show-errors || die "aws s3 cp failed"
            echo "✓ pushed to $target"
            ;;
        local)
            local dst
            dst=$(expand_local "$target")
            mkdir -p "$(dirname "$dst")" || die "cannot create parent dir of $dst" 4
            echo "→ pushing $file ($size bytes) to $dst"
            cp "$file" "$dst" || die "cp failed"
            echo "✓ pushed to $dst"
            ;;
    esac
}

pull_file() {
    local source="$1" out="$2"
    out=$(expand_local "$out")
    mkdir -p "$(dirname "$out")" || die "cannot create parent dir of $out" 4

    case "$(scheme_of "$source")" in
        s3)
            ensure_aws
            echo "→ pulling $source → $out"
            aws s3 cp "$source" "$out" --only-show-errors || die "aws s3 cp failed"
            ;;
        local)
            local src
            src=$(expand_local "$source")
            [ -f "$src" ] || die "source file not found: $src" 4
            echo "→ pulling $src → $out"
            cp "$src" "$out" || die "cp failed"
            ;;
    esac
    local size
    size=$(stat -f%z "$out" 2>/dev/null || stat -c%s "$out" 2>/dev/null || echo "?")
    echo "✓ pulled ($size bytes) to $out"
}

case "$MODE" in
    push)
        [ -n "$SRC" ] && [ -n "$DST" ] || { usage; exit 2; }
        push_file "$SRC" "$DST"
        ;;
    pull)
        [ -n "$SRC" ] && [ -n "$DST" ] || { usage; exit 2; }
        pull_file "$SRC" "$DST"
        ;;
    -h|--help|help|"")
        usage; exit 0
        ;;
    *)
        echo "unknown mode: $MODE" >&2
        usage; exit 2
        ;;
esac
