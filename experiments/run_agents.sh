#!/bin/sh
# Run real LLM agents (Claude, through tau2's litellm client) on the flagged tasks,
# then re-grade the trajectories offline.
# THIS SPENDS MONEY. It needs ANTHROPIC_API_KEY and refuses to start without --yes.
# Nothing in `make check` or CI runs it.
#
#   sh experiments/run_agents.sh --yes smoke   # 1 simulation: check the setup before spending more
#   sh experiments/run_agents.sh --yes pilot   # 1 agent model x 1 trial x 20 tasks = 20 simulations
#   sh experiments/run_agents.sh --yes full    # 2 agent models x 4 trials x 63 tasks = 504 simulations
#
# Judges: tau2's NL-assertion judge is hardcoded to an OpenAI model (upstream #474)
# and its default communicate judge is an OpenAI model too. With only an Anthropic
# key, this script (a) leaves out retail tasks whose reward needs the NL judge and
# (b) scores airline communicate_info with tau2's substring scorer. The audit's own
# evaluator runs made the same choices.
#
# Sampling: Claude 5.5 models reject a non-default temperature, and tau2 sends
# temperature=0 by default. The empty JSON objects below replace tau2's defaults.
# The smoke run is there to confirm no temperature reaches the API.
set -eu
[ "${1:-}" = "--yes" ] || { echo "refusing to run: pass --yes to confirm you accept the API spend" >&2; exit 2; }
[ -n "${ANTHROPIC_API_KEY:-}" ] || { echo "ANTHROPIC_API_KEY is not set" >&2; exit 2; }
MODE=${2:-pilot}

TAU2=${TAU2:-.venv-tau2/bin/tau2}
PY=${PY:-.venv-tau2/bin/python}
export TAU2_DATA_DIR=${TAU2_DATA_DIR:-third_party/tau2-bench-data/data}
OUT=${OUT:-experiments/runs}
USER_LLM=${USER_LLM:-anthropic/claude-haiku-5-5}
LLM_ARGS='{}'

# Flagged tasks (see results/REPORT.md) that tau2 can score without an OpenAI judge.
AIRLINE_PILOT="0 2 9 13 21 26 29 32 39 44"
RETAIL_PILOT="10 12 25 30 41 50 57 61 66 98"
RETAIL_FULL="10 12 25 30 31 32 41 50 57 61 65 66 98"

case "$MODE" in
  smoke) AGENTS="anthropic/claude-sonnet-5-5"; TRIALS=1; AIRLINE="39"; RETAIL="" ;;
  pilot) AGENTS="anthropic/claude-sonnet-5-5"; TRIALS=1; AIRLINE=$AIRLINE_PILOT; RETAIL=$RETAIL_PILOT ;;
  full)  AGENTS="anthropic/claude-sonnet-5-5 anthropic/claude-haiku-5-5"; TRIALS=4; AIRLINE="all"; RETAIL=$RETAIL_FULL ;;
  *) echo "mode must be smoke, pilot or full" >&2; exit 2 ;;
esac

sh scripts/fetch_tau2_data.sh
mkdir -p "$OUT"
for agent in $AGENTS; do
  tag=$(echo "$agent" | tr '/:' '__')
  common="--agent-llm $agent --agent-llm-args $LLM_ARGS --user-llm $USER_LLM --user-llm-args $LLM_ARGS --num-trials $TRIALS --max-concurrency 4 --communicate-scorer substring"
  if [ "$AIRLINE" = "all" ]; then
    # shellcheck disable=SC2086
    "$TAU2" run --domain airline $common --save-to "$OUT/${MODE}_airline_$tag"
  else
    # shellcheck disable=SC2086
    "$TAU2" run --domain airline $common --task-ids $AIRLINE --save-to "$OUT/${MODE}_airline_$tag"
  fi
  if [ -n "$RETAIL" ]; then
    # shellcheck disable=SC2086
    "$TAU2" run --domain retail $common --task-ids $RETAIL --save-to "$OUT/${MODE}_retail_$tag"
  fi
done

# Re-grading makes no model calls.
for f in "$OUT"/"$MODE"_*; do
  case "$f" in *.regrade.json) continue ;; esac
  "$PY" experiments/regrade.py "$f" --out "$f.regrade.json"
done
