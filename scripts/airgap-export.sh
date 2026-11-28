#!/usr/bin/env bash
# Kit d'installation airgap (côté connecté, Docker seulement) : scripts/airgap-export.sh
# Produit dist/legiclone-<version>/ : image Docker (docker save), compose.yaml, INSTALL.md et SHA256SUMS.
# Le corpus n'en fait pas partie : il voyage dans un bundle signé (python -m legiclone sync).
set -euo pipefail

cd "$(dirname "$0")/.."
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
IMAGE="legiclone:${VERSION}"
OUT="dist/legiclone-${VERSION}"

export LEGICLONE_VERSION="$VERSION"
docker compose build app
rm -rf "$OUT"
mkdir -p "$OUT"
docker save "$IMAGE" | gzip > "$OUT/legiclone-image-${VERSION}.tar.gz"
cp compose.yaml "$OUT/"
cp docs/INSTALL.md "$OUT/"
(cd "$OUT" && sha256sum -- * > SHA256SUMS)
echo "Kit prêt : $OUT"
ls -lh "$OUT"
