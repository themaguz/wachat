#!/usr/bin/env bash
# Publish the Wachat release to GitHub.
#
# Usage:
#   GH_TOKEN=<personal-access-token> ./packaging/publish-release.sh
#
# The token is read only from the GH_TOKEN environment variable and is never
# written to disk or echoed. Requires the "repo" scope (classic PAT) or
# "Contents: read and write" (fine-grained PAT).
#
# The script publishes tag "<name>-v<version>" (default name: wachat) and
# uploads the .deb, .AppImage, and SHA256SUMS from dist/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

OWNER="${WACHAT_OWNER:-themaguz}"
REPO="${WACHAT_REPO:-wachat}"
VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' wachat/config.py)"
TAG="${WACHAT_TAG:-v$VERSION}"
TITLE="${WACHAT_TITLE:-Wachat $TAG — First public release}"
NOTES="$ROOT/docs/RELEASE_NOTES.md"

if [ -z "$VERSION" ]; then
    echo "Could not read APP_VERSION from wachat/config.py" >&2
    exit 1
fi

DEB="$ROOT/dist/wachat_${VERSION}_amd64.deb"
APPIMAGE="$ROOT/dist/Wachat-${VERSION}-x86_64.AppImage"
SUMS="$ROOT/dist/SHA256SUMS"

for f in "$DEB" "$APPIMAGE" "$SUMS" "$NOTES"; do
    if [ ! -f "$f" ]; then
        echo "Missing file: $f" >&2
        echo "Run 'bash packaging/build.sh all' first." >&2
        exit 1
    fi
done

if [ -z "${GH_TOKEN:-}" ]; then
    echo "GH_TOKEN is not set." >&2
    echo "Create a token at https://github.com/settings/tokens and run:" >&2
    echo "  GH_TOKEN=<your-pat> ./packaging/publish-release.sh" >&2
    exit 1
fi

echo "==> Publishing $OWNER/$REPO tag $TAG"

# ---------------------------------------------------------------- via gh CLI
if command -v gh >/dev/null 2>&1; then
    echo "==> Using GitHub CLI"
    GH_TOKEN="$GH_TOKEN" gh release create "$TAG" \
        "$DEB" "$APPIMAGE" "$SUMS" \
        --repo "$OWNER/$REPO" \
        --title "$TITLE" \
        --notes-file "$NOTES" \
        --verify-tag 2>/dev/null \
        || GH_TOKEN="$GH_TOKEN" gh release create "$TAG" \
            "$DEB" "$APPIMAGE" "$SUMS" \
            --repo "$OWNER/$REPO" \
            --title "$TITLE" \
            --notes-file "$NOTES"
    echo "==> Done: https://github.com/$OWNER/$REPO/releases/tag/$TAG"
    exit 0
fi

# ------------------------------------------------------------- via curl/API
echo "==> GitHub CLI not found; using the REST API"

API="https://api.github.com/repos/$OWNER/$REPO"
AUTH_HEADER="Authorization: Bearer $GH_TOKEN"

# Create the release (or reuse it if it already exists).
BODY="$(
    python3 - "$TAG" "$TITLE" "$NOTES" <<'PY'
import json, sys
tag, title, notes_path = sys.argv[1], sys.argv[2], sys.argv[3]
with open(notes_path, encoding="utf-8") as fh:
    notes = fh.read()
print(json.dumps({
    "tag_name": tag,
    "name": title,
    "body": notes,
    "draft": False,
    "prerelease": False,
}))
PY
)"

RESP="$(curl -fsSL -X POST "$API/releases" \
    -H "$AUTH_HEADER" \
    -H "Accept: application/vnd.github+json" \
    -H "Content-Type: application/json" \
    -d "$BODY" 2>/dev/null)" || {
    # Release may already exist; look it up.
    RESP="$(curl -fsSL "$API/releases/tags/$TAG" \
        -H "$AUTH_HEADER" -H "Accept: application/vnd.github+json")"
}

UPLOAD_URL="$(
    printf '%s' "$RESP" | python3 -c \
        'import json,sys; print(json.load(sys.stdin)["upload_url"].split("{")[0])'
)"
RELEASE_HTML="$(
    printf '%s' "$RESP" | python3 -c \
        'import json,sys; print(json.load(sys.stdin).get("html_url",""))'
)"

upload() {
    local file="$1" name
    name="$(basename "$file")"
    echo "==> Uploading $name"
    curl -fsSL -X POST "$UPLOAD_URL?name=$name" \
        -H "$AUTH_HEADER" \
        -H "Accept: application/vnd.github+json" \
        -H "Content-Type: application/octet-stream" \
        --data-binary @"$file" >/dev/null
}

upload "$DEB"
upload "$APPIMAGE"
upload "$SUMS"

echo "==> Done: ${RELEASE_HTML:-https://github.com/$OWNER/$REPO/releases/tag/$TAG}"