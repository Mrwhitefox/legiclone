#!/usr/bin/env bash
# Test de bout en bout de la procédure airgap sur les fixtures, SANS RÉSEAU (ADR 0007).
# À lancer sur l'hôte (Docker seulement) : scripts/airgap-test.sh
#   1. clé de signature jetable, bundle signé des fixtures LEGI, CONSTIT, CASS, JADE et JORF (sync --no-download) ;
#   2. import du bundle (tous ses fonds) avec le service compose `import` (network_mode: none) ;
#   3. un bundle altéré est refusé ;
#   4. serve sans réseau, puis requêtes depuis le conteneur : API, page d'accueil, MCP.
set -euo pipefail

cd "$(dirname "$0")/.."
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
IMAGE="legiclone:${VERSION}"
WORK=$(mktemp -d)
NAME="legiclone-airgap-test-$$"
USER_ARGS=(--user "$(id -u):$(id -g)")
export LEGICLONE_VERSION="$VERSION" LEGICLONE_DATA="$WORK/data" LEGICLONE_BUNDLES="$WORK/data/bundles" \
       LEGICLONE_KEYS="$WORK/keys" UID GID="$(id -g)"

cleanup() {
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    rm -rf "$WORK"
}
trap cleanup EXIT

step() { printf '\n== %s\n' "$*"; }
run_offline() { docker run --rm --network none "${USER_ARGS[@]}" -v "$WORK:/work" "$@"; }

step "Image $IMAGE"
docker compose build app

step "Clé de signature jetable"
mkdir -p "$WORK/keys" "$WORK/data/tarballs"
cp tests/fixtures/*.tar.gz "$WORK/data/tarballs/"
run_offline --entrypoint python "$IMAGE" -c "
from legiclone.bundle import ssh_keygen
r = ssh_keygen(['-q', '-t', 'ed25519', '-N', '', '-C', 'airgap-test', '-f', '/work/keys/legiclone_sign'])
assert r.returncode == 0, r.stderr"
echo "legiclone $(cat "$WORK/keys/legiclone_sign.pub")" > "$WORK/keys/allowed_signers"

step "sync --no-download (sans réseau)"
run_offline -v "$WORK/data:/data" -v "$WORK/keys:/keys:ro" "$IMAGE" sync --no-download --key /keys/legiclone_sign
BUNDLE=$(basename "$(ls -d "$WORK"/data/bundles/legiclone-bundle-*)")

step "Bundle altéré : doit être refusé"
cp -r "$WORK/data/bundles/$BUNDLE" "$WORK/data/bundles/altere"
printf 'x' >> "$WORK/data/bundles/altere/MANIFEST.json"
if docker compose --profile airgap run --rm import bundle /bundles/altere --data-dir /data/altere; then
    echo "ÉCHEC : le bundle altéré a été accepté" >&2
    exit 1
fi
rm -rf "$WORK/data/bundles/altere"

step "import bundle (service compose, network_mode: none)"
docker compose --profile airgap run --rm import bundle "/bundles/$BUNDLE"

step "serve sans réseau"
docker run -d --name "$NAME" --network none "${USER_ARGS[@]}" -v "$WORK/data:/data:ro" "$IMAGE" >/dev/null
docker exec "$NAME" python -c "
import json, time, urllib.request
base = 'http://127.0.0.1:8000'
for _ in range(60):
    try:
        urllib.request.urlopen(base + '/api/legi/corpus', timeout=2); break
    except OSError:
        time.sleep(0.5)
corpus = json.load(urllib.request.urlopen(base + '/api/legi/corpus'))
assert corpus['corpus_date'] == '2026-11-16' and corpus['data']['search_available'], corpus
art = json.load(urllib.request.urlopen(base + '/api/legi/texts/LEGITEXT000006070721/articles/1240?date=2020-01-01'))
assert art['data']['id'] == 'LEGIARTI000032041571', art
constit = json.load(urllib.request.urlopen(base + '/api/constit/corpus'))
assert constit['corpus_date'] == '2026-11-23' and constit['data']['search_available'], constit
dec = json.load(urllib.request.urlopen(base + '/api/constit/decisions/CONSTEXT000017665605'))
assert dec['data']['id'] == 'CONSTEXT000017665605', dec
cass = json.load(urllib.request.urlopen(base + '/api/cass/corpus'))
assert cass['corpus_date'] == '2026-11-25' and cass['data']['search_available'], cass
jd = json.load(urllib.request.urlopen(base + '/api/cass/decisions/JURITEXT000021472282'))
assert jd['data']['id'] == 'JURITEXT000021472282', jd
jade = json.load(urllib.request.urlopen(base + '/api/jade/corpus'))
assert jade['corpus_date'] == '2026-11-28' and jade['data']['search_available'], jade
ce = json.load(urllib.request.urlopen(base + '/api/jade/decisions/CETATEXT000025402136'))
assert ce['data']['id'] == 'CETATEXT000025402136', ce
jorf = json.load(urllib.request.urlopen(base + '/api/jorf/corpus'))
assert jorf['corpus_date'] == '2026-11-29' and jorf['data']['search_available'], jorf
txt = json.load(urllib.request.urlopen(base + '/api/jorf/texts/JORFTEXT000055160377'))
assert txt['data']['id'] == 'JORFTEXT000055160377', txt
assert b'Lexpresso' in urllib.request.urlopen(base + '/').read()
req = urllib.request.Request(base + '/mcp', method='POST',
    data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}).encode(),
    headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'})
tools = json.load(urllib.request.urlopen(req))['result']['tools']
assert any(t['name'] == 'get_article_at' for t in tools), tools
assert any(t['name'] == 'get_decision' for t in tools), tools
print('API, web et MCP : OK (LEGI du', corpus['corpus_date'] + ', CONSTIT du', constit['corpus_date'] + ', CASS du', cass['corpus_date'] + ', JADE du', jade['corpus_date'] + ', JORF du', jorf['corpus_date'] + ')')
"

step "Succès : procédure airgap validée sans réseau"
