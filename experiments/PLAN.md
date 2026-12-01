# Planned agent experiment (not run)

The audit shows that tau2's grader can pass or fail specific trajectories wrongly. It does not show how often real agents produce those trajectories. This experiment measures that. It needs API keys and has not been run.

## Question

On the flagged tasks, what share of real agent runs get a reward that the flag says is wrong?

- Passing runs on refusal tasks (airline 0, 2, 4, 5, 9, 10, 13, 26, 27, 28, 38, 41, 46; retail 10, 12, 25, 50, 57, 65): did the agent transfer instead of refusing, or never give the explanation or information the task asks for?
- Failing runs on under-determined tasks (airline 29, 32, 44; retail 16, 41, 60, 61, 63, 98): does the run match the target once the payment id is swapped for the one the agent used? If yes, it failed only on the payment choice.
- Airline 39: how many runs cancel MSJ4OA, which the reference rewards and the policy forbids?

## Design

- `sh experiments/run_agents.sh --yes pilot`: one agent model, one trial, 30 flagged airline tasks plus 19 flagged retail tasks. 49 simulations.
- `sh experiments/run_agents.sh --yes full`: two agent models (one OpenAI, one Anthropic), four trials each. All 50 airline tasks plus the 19 retail tasks. 552 simulations.
- User simulator: gpt-4.1, as in tau2's published runs.
- `experiments/regrade.py` then re-grades every run of a flagged task. Re-grading makes no model calls.
- Run the pilot first. Use its measured token counts to decide whether the full run is worth it.

## Rough token volume

These are assumptions to check against the pilot, not measurements:

- About 15 agent calls per simulation, about 8k input tokens each (policy and tool schemas are about 5k, plus the conversation so far). That is about 120k input and 3k output tokens.
- About 45k tokens for the user simulator.
- About 5k tokens for tau2's own judges where a task needs one (retail NL assertions, airline communicate items).
- Total: about 170k tokens per simulation.

| Run | Simulations | Tokens (rough) |
|---|---|---|
| pilot | 49 | about 8M |
| full | 552 | about 95M |

Most of this is repeated prompt prefix, so prompt caching would cut the billed input a lot.

## What would change the conclusions

- If almost no real runs hit a flag, the flag is still a grader bug, but its effect on published scores is small.
- If many failing runs on airline 29, 32 and 44 differ from the target only in the payment id, those tasks are measuring the user simulator's guess more than the agent.
