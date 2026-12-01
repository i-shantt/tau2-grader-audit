#!/bin/sh
# Sparse checkout of tau2-bench's data/ tree at the pinned commit, for `make evaluate`.
# The evaluator needs whole domain directories (databases, user databases,
# knowledge-base documents), not just the task files `make fetch` downloads.
set -eu
COMMIT=$(sed -n 's/^# commit: *//p' third_party/MANIFEST.txt)
DEST=third_party/tau2-bench-data
if [ -f "$DEST/.commit" ] && [ "$(cat "$DEST/.commit")" = "$COMMIT" ]; then
  echo "tau2-bench data at $COMMIT already present in $DEST" >&2
  exit 0
fi
rm -rf "$DEST"
git init -q "$DEST"
cd "$DEST"
git remote add origin https://github.com/sierra-research/tau2-bench.git
git config core.sparseCheckout true
cat > .git/info/sparse-checkout <<'EOF'
/data/tau2/domains/airline/
/data/tau2/domains/retail/
/data/tau2/domains/telecom/
/data/tau2/domains/banking_knowledge/
/data/tau2/domains/mock/
!/data/tau2/domains/*/tasks_voice.json
!/data/tau2/domains/*/audio_difficulty.json
EOF
git fetch -q --depth 1 --filter=blob:none origin "$COMMIT"
git checkout -q FETCH_HEAD
echo "$COMMIT" > .commit
echo "tau2-bench data at $COMMIT checked out in $DEST" >&2
