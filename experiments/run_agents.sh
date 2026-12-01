#!/bin/sh
# Run real LLM agents on the flagged tasks, then re-grade the trajectories.
# THIS SPENDS MONEY. It needs provider API keys in the environment and refuses
# to start without --yes. Nothing in `make check` or CI runs it.
#
#   sh experiments/run_agents.sh --yes [pilot|full]
#
# pilot: 1 agent model x 1 trial on the flagged airline + retail tasks (49 simulations)
# full:  2 agent models x 4 trials on all 50 airline tasks + the flagged retail tasks (552 simulations)
set -eu
[ "${1:-}" = "--yes" ] || { echo "refusing to run: pass --yes to confirm you accept the API spend" >&2; exit 2; }
MODE=${2:-pilot}

TAU2=${TAU2:-.venv-tau2/bin/tau2}
export TAU2_DATA_DIR=${TAU2_DATA_DIR:-third_party/tau2-bench-data/data}
OUT=${OUT:-experiments/runs}
USER_LLM=${USER_LLM:-gpt-4.1-2025-04-14}          # tau2's usual user simulator
AGENTS_PILOT="gpt-4.1-2025-04-14"
AGENTS_FULL="gpt-4.1-2025-04-14 claude-sonnet-4-5"  # one OpenAI, one Anthropic agent

# Flagged tasks (see results/REPORT.md). Airline: every confirmed flag plus the
# refusal tasks where a do-nothing or transfer-only trajectory passes.
AIRLINE_FLAGGED="0 1 2 3 4 5 6 9 10 12 13 21 26 27 28 29 31 32 34 36 38 39 41 43 44 45 46 47 48 49"
RETAIL_FLAGGED="10 12 16 25 30 31 32 38 41 50 57 60 61 63 64 65 66 98 105"

if [ "$MODE" = "full" ]; then AGENTS=$AGENTS_FULL; TRIALS=4; AIRLINE_TASKS=""; else AGENTS=$AGENTS_PILOT; TRIALS=1; AIRLINE_TASKS=$AIRLINE_FLAGGED; fi

sh scripts/fetch_tau2_data.sh
mkdir -p "$OUT"
for agent in $AGENTS; do
  tag=$(echo "$agent" | tr '/:' '__')
  if [ -n "$AIRLINE_TASKS" ]; then
    # shellcheck disable=SC2086
    "$TAU2" run --domain airline --agent-llm "$agent" --user-llm "$USER_LLM" --num-trials "$TRIALS" \
      --task-ids $AIRLINE_TASKS --max-concurrency 4 --save-to "$OUT/airline_$tag"
  else
    "$TAU2" run --domain airline --agent-llm "$agent" --user-llm "$USER_LLM" --num-trials "$TRIALS" \
      --max-concurrency 4 --save-to "$OUT/airline_$tag"
  fi
  # shellcheck disable=SC2086
  "$TAU2" run --domain retail --agent-llm "$agent" --user-llm "$USER_LLM" --num-trials "$TRIALS" \
    --task-ids $RETAIL_FLAGGED --max-concurrency 4 --save-to "$OUT/retail_$tag"
done

# Re-grading itself makes no model calls.
for f in "$OUT"/*; do
  TAU2_DATA_DIR=$TAU2_DATA_DIR .venv-tau2/bin/python experiments/regrade.py "$f" --out "$f.regrade.json"
done
