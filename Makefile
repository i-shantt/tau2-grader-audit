PY ?= python3
TAU2_PY ?= .venv-tau2/bin/python
TAU2_COMMIT := $(shell sed -n 's/^\# commit: *//p' third_party/MANIFEST.txt)

.PHONY: fetch test report check evaluate tau2-env

# Download the pinned tau2-bench task files (sha256-checked).
fetch:
	$(PY) scripts/fetch_tau2.py

test:
	$(PY) -m unittest discover -s tests -t .

# Rebuild results/ from the pinned task files, review/ and results/evaluator_runs.json.
# No network after fetch, no tau2 install, no model calls. Python 3.10+.
report: fetch
	$(PY) -m graderaudit report --tau2-root third_party/tau2-bench --review review --out results

check:
	$(MAKE) report
	$(MAKE) test

# Re-run the constructed trajectories through tau2's own evaluator.
# Needs Python 3.12+ and tau2 installed at the pinned commit (see tau2-env). No model calls.
evaluate:
	sh scripts/fetch_tau2_data.sh
	TAU2_DATA_DIR=third_party/tau2-bench-data/data $(TAU2_PY) -m graderaudit.evaluate --out results

tau2-env:
	python3 -m venv .venv-tau2
	.venv-tau2/bin/pip install -q "tau2 @ git+https://github.com/sierra-research/tau2-bench@$(TAU2_COMMIT)" audioop-lts==0.2.2 websockets==17.4 rank-bm25==0.2.2
