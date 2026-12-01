# Planned agent experiment (not run)

The audit shows that tau2's grader can pass or fail specific trajectories wrongly. It does not show how often real agents produce those trajectories. This experiment measures that. It needs an Anthropic API key and has not been run.

## Question

On the flagged tasks, what share of real agent runs get a reward that the flag says is wrong?

- Passing runs on refusal and hand-off tasks (airline 0, 2, 9, 13, 26; retail 10, 12, 25, 50, 57, 65): did the agent transfer instead of refusing, or never give the explanation or information the task asks for?
- Failing runs on under-determined tasks (airline 21, 29, 32, 44; retail 41, 61, 66, 98): does the run match the target once the payment id is swapped for the one the agent used? If yes, it failed only on the payment choice.
- Airline 39: how many runs cancel MSJ4OA, which the reference rewards and the policy forbids?

## Design

All models are Claude, called through tau2's litellm client:

- agent: `claude-sonnet-5-5` (pilot and full) and `claude-haiku-5-5` (full only);
- user simulator: `claude-haiku-5-5`.

Runs:

- `sh experiments/run_agents.sh --yes smoke`: 1 simulation (airline 39). Checks the key, the model ids, and that no temperature is sent (tau2 sends temperature=0 by default, which Claude 5.5 models reject; the script overrides it).
- `sh experiments/run_agents.sh --yes pilot`: 1 agent, 1 trial, 10 airline + 10 retail flagged tasks. 20 simulations.
- `sh experiments/run_agents.sh --yes full`: 2 agents, 4 trials, all 50 airline tasks plus 13 flagged retail tasks. 504 simulations.

Then `experiments/regrade.py` re-grades every run of a flagged task. Re-grading makes no model calls.

Two limits come from using only an Anthropic key:

- tau2's NL-assertion judge is hardcoded to an OpenAI model ([#474](https://github.com/sierra-research/tau2-bench/issues/474)). So retail tasks whose reward needs it (retail 16, 38, 60, 63 among the flagged ones) are left out.
- Airline communicate_info is scored with tau2's substring scorer instead of the default OpenAI semantic judge. This affects 6 airline tasks.

The user simulator is a different model from the one tau2's published numbers use (gpt-4.1). Rewards are therefore not comparable to the leaderboard. The question here is only how often the flagged grader errors occur.

## Rough token volume

These are assumptions to check against the smoke and pilot runs, not measurements:

- About 15 agent calls per simulation, about 8k input tokens each (policy and tool schemas are about 5k, plus the conversation so far). That is about 120k input and 3k output tokens.
- About 45k tokens for the user simulator.
- Total: about 170k tokens per simulation.

| Run | Simulations | Tokens (rough) |
|---|---|---|
| smoke | 1 | about 0.2M |
| pilot | 20 | about 3.5M |
| full | 504 | about 85M |

Most of this is repeated prompt prefix, so prompt caching would cut the billed input a lot. Run the pilot first and use its measured token counts to decide on the full run.

## What would change the conclusions

- If almost no real runs hit a flag, the flag is still a grader bug, but its effect on published scores is small.
- If many failing runs on airline 29, 32 and 44 differ from the target only in the payment id, those tasks measure the user simulator's guess more than the agent.
