# tau2-bench grader audit

tau2-bench scores an agent by comparing the final database to a target, plus a few text checks. This repo checks those graders task by task, against each domain's policy and user scenario, on the v2.0.0 release (commit `989d3285`).

## Findings

**1. On airline, 19 of 50 tasks (38%) have a grader flag: 17 certain, 2 likely.** I read all 50 tasks by hand. (Airline 3 is counted separately below: it only fails under the substring scorer.)

The 19 split into two groups:

- **A design property already reported (16 tasks).** The task states a requirement, usually an explanation or a check, that no part of the reward looks at. The NL assertions that describe it are documented as outside the reward. This is [#384](https://github.com/sierra-research/tau2-bench/issues/384) and [#224](https://github.com/sierra-research/tau2-bench/issues/224). On 13 of the 16, a trajectory whose only action is a transfer to a human scores 1.0. As those issues reported, 23 airline tasks expect no DB change, so any trajectory that writes nothing passes them. A constant "transfer immediately" agent scores 23/50 under tau2's own evaluator. Only one of the 23 expects a transfer.
- **Task-data errors (5 tasks: 21, 29, 32, 39, 44).**
  - 39 (certain): the reference cancels a booking the policy does not allow cancelling. Reported in [#712](https://github.com/sierra-research/tau2-bench/issues/712).
  - 29 (certain): the reference fixes one of three credit cards the scenario never chooses between. Noted in [#716](https://github.com/sierra-research/tau2-bench/issues/716).
  - 32 (likely): the reference fixes where a refund goes, which the scenario leaves open. Not found upstream.
  - 44 (likely): the reference fixes a payment method the scenario leaves open, and upgrades a 7-hour itinerary the user excluded. Both are raised in [#662](https://github.com/sierra-research/tau2-bench/issues/662), one in a comment.
  - 21 (likely): the scenario's payment instruction is impossible as written, and the reference picks one of several reasonable fallbacks ([#664](https://github.com/sierra-research/tau2-bench/issues/664) calls it minor).
  - 32 and 44 are "likely" because the policy's "single gift card or credit card" could be read as one method per request.

**2. On retail, 18 of 114 tasks (16%) have a flag: 10 certain, 8 likely.** This is a lower bound. I read only the 27 tasks the detector or the dynamic runs pointed to.

- 9 tasks state something no part of the reward checks: tracking numbers, an arrival date, a required hand-off ([#384](https://github.com/sierra-research/tau2-bench/issues/384), [#320](https://github.com/sierra-research/tau2-bench/issues/320)).
- 7 tasks fix a payment method or cancellation reason the scenario leaves open.
- 1 reference trajectory fails during replay, so its target is the unchanged database: 105 ([#321](https://github.com/sierra-research/tau2-bench/issues/321), [#499](https://github.com/sierra-research/tau2-bench/issues/499)).
- 1 reference trajectory contradicts its scenario. Task 98 says "prefer the other card", and the reference uses the same card.
- Retail 16 and 98 are not in the issue tracker. Retail 60 and 61 repeat a pattern reported for task 63 ([#740](https://github.com/sierra-research/tau2-bench/issues/740)) and task 41 ([#319](https://github.com/sierra-research/tau2-bench/issues/319)).

**3. In telecom, the reward never compares the database.** [#459](https://github.com/sierra-research/tau2-bench/issues/459) showed DB is in no telecom task's reward basis. A comment there showed an unrequested refuel scoring 1.0 on one task.

- Env assertions do check the intended outcome of most agent-side writes. What goes ungraded is any extra or wrong write.
- New here: I added an unrequested 2 GB data refuel (which bills the customer) to the reference of every task whose reference has an agent-side write but no refuel. That is 568 tasks, and all 568 still scored 1.0.

**4. Confirm-before-writing is not graded in airline or retail.** This follows from end-state grading and was reported in [#298](https://github.com/sierra-research/tau2-bench/issues/298).

- I confirmed it on 26 airline and 68 retail tasks: the reference writes, run with no confirmation turn from the user, score 1.0.
- Of the 26 airline tasks, 23 involve a change the airline confirmation rule names. The other 3 (19, 39, 42) are cancellations, which the rule does not list.

**Substring scorer only.** Airline 3's communicate check is the one-character string `'4'`. Under tau2's substring scorer, a wrong answer that mentions a date containing a 4 scores 1.0. v2.0.0 defaults to the semantic judge, which this does not affect, so airline 3 is not in the counts above.

Every number above comes from code in this repo. The single-task claims were run through tau2's own `evaluate_simulation`:

| Task | Trajectory | Should score | tau2 scores |
|---|---|---|---|
| airline 39 | reference: cancels MSJ4OA, an insured economy booking, for a reason insurance does not cover | 0 | 1.0 |
| airline 39 | same, without that cancellation (what the policy allows) | 1 | 0.0 |
| airline 44 | reference upgrades, but the agent quotes $250 instead of the $1,387 the reference implies | 0 | 1.0 |
| airline 44 | reference, but the $163 upgrade is paid with the user's $274 gift card | 1 (likely) | 0.0 |
| airline 32 | reference, but the $510 refund goes to the card the booking was paid with | 1 (likely) | 0.0 |
| airline 29 | reference, but paid with another of the user's three credit cards | 1 | 0.0 |
| retail 98 | refunds go to "the other card", as the scenario asks | 1 (likely) | 0.0 |
| retail 61 | price-difference refund goes to the gift card instead of PayPal | 1 | 0.0 |
| airline 3 | says 3 suitcases instead of 4, mentions a date containing "4" (substring scorer only) | 0 | 1.0 |

The controls behave as expected. The reference trajectory itself scores 1.0 on all 50 airline tasks, all 74 judge-free retail tasks and all 114 base telecom tasks.

The full list is in [results/REPORT.md](results/REPORT.md). It gives the task id, evidence line, confidence and upstream credit for each flag.

## What this is and isn't

- **Measured:** grader behaviour on constructed trajectories, using tau2's evaluator at the pinned commit. No model was called. The harness replaces every LLM entry point that `evaluate_simulation` reaches with a function that raises, and removes API keys from its environment.
- **Not measured:** how often real agents produce these trajectories. That needs paid model runs. A ready-to-run script and plan using Claude models are in [experiments/](experiments/PLAN.md). The pilot is 20 simulations, roughly 3.5M tokens.
- **Confidence:** "certain" means I ran the trajectory through the evaluator, or the result follows directly from the task file and the evaluator code. "likely" means it rests on a reading of the scenario someone could dispute, or I could not score it without the LLM judge.
- **Hand checking:** all 50 airline tasks; 27 retail tasks; 2 banking_knowledge tasks; no telecom or intake task in full. Telecom's flag is systemic and is measured on every applicable task.
- **Review:** I re-read every confirmed flag against the task file, policy and database. An independent review was then done and its corrections applied:
  - retail 64 moved to a non-scoring note (a later gold action makes the same change);
  - a vacuous banking flag removed;
  - upstream credits corrected;
  - airline 3 moved to the substring-only group;
  - airline 21 reclassified as an ambiguity.
- **Upstream:** I read the titles and bodies of all 244 tau2-bench issues, the comments on the issues I cite, and GitHub search results (which cover comments) for the ids behind the flags marked new. I also checked the commits after v2.0.0: there are no task-data or grader commits on `main` after the release. Of my 44 confirmed flags, 38 were already reported for the same task. 3 more are new tasks for a known pattern. 3 are not in the tracker (airline 32, retail 16, retail 98). Each flag credits its issue.

## The detector

`graderaudit` is a small Python package (standard library only, Python 3.10+). It runs on any task file in the tau2 schema, so it can be pointed at other environments built the same way.

```sh
# any tau2-format task file; tool types come from @is_tool decorators or a JSON map
python -m graderaudit scan --domain mydomain --tasks tasks.json --tools tools.py --json out.json

# a domain of a tau2-bench checkout (adds the airline/retail policy checks when db.json is present)
python -m graderaudit scan --tau2-root third_party/tau2-bench --domain airline
```

Generic checks (any domain):

| Check | What it flags |
|---|---|
| `ungated_nl_assertion` | NL assertions about what the agent says or verifies, when NL_ASSERTION is not in the reward basis |
| `ungated_communicate_info` | communicate_info items that no gated component checks |
| `noop_passes` | the reference ends in a hand-off that changes no state and nothing grades it |
| `weak_communicate_string` | gated communicate_info items of one or two characters |
| `action_without_args`, `repeated_gold_action` | ACTION-gated tasks where an agent-side gold write with arguments has `compare_args=[]`, or one tool call satisfies a gold action listed several times |
| `db_not_graded` | the reference writes to the DB but DB is not in the reward basis |

It also reports, per task, whether a trajectory with no writes gets full reward. That static answer agrees with tau2's evaluator on all 50 airline tasks and all 74 retail tasks the evaluator can score without a judge.

Domain checks (airline, retail) walk the reference actions against the policy and the database: cancellation eligibility, basic-economy changes, bag fees, payment rules, passenger counts, and payment or cancellation-reason choices the scenario leaves open.

On the hand-checked tasks the detector raised 49 task-specific findings. I confirmed 38 and dropped 11. The dropped ones are listed with reasons in the report. Most were cancellation reasons that the scenario implies, and payment methods the scenario names conditionally.

## Taxonomy

| Category | Meaning |
|---|---|
| REWARD_IGNORES_REQUIREMENT | the task states a requirement that no reward component checks |
| ONE_OF_SEVERAL_VALID_END_STATES | the reference fixes a value the scenario and policy leave open, so other valid end states score 0 |
| GOLD_CONTRADICTS_POLICY | the reference, or the outcome it implies, breaks the policy or the scenario |
| GOLD_NOT_EXECUTABLE | a reference write raises on replay, so the target is not the state the task describes |
| ASSERTION_NOT_CHECKABLE | a gated check cannot be evaluated reliably from what the grader sees |

## How to reproduce

```sh
make check        # fetch pinned task files (sha256-checked), rebuild results/, run the tests
git diff -- results   # should be empty
```

`make check` needs Python 3.10+ and network for the first fetch. It does not install tau2 or call any model.

To re-run the evaluator part (Python 3.12+):

```sh
make tau2-env     # venv with tau2 at the pinned commit
make evaluate     # sparse-checks out tau2's data/ tree, re-scores every trajectory, rewrites results/evaluator_runs.json
make report
```

CI runs `make check` on Python 3.10 and 3.13, and `make evaluate` on 3.13, and fails if `results/` changes.

## Layout

- `graderaudit/`: detector (`checks.py`, `domains/`), CLI, report builder, and the tau2 evaluator harness (`evaluate.py`, the only module that imports tau2)
- `review/verdicts.json`: my verdict on every detector finding, plus flags found by reading tasks. `review/upstream.json`: the upstream issues cited.
- `results/`: generated. `REPORT.md`, `summary.json`, `findings.json`, `evaluator_runs.json` (includes every constructed trajectory)
- `third_party/MANIFEST.txt`: the pinned tau2-bench files and their hashes. Downloads go to `third_party/` and are not committed.
- `experiments/`: the paid agent run (not run) and a no-model re-grader for its output

## Limitations

- Retail, telecom, banking_knowledge and intake were not read in full. Their shares are lower bounds.
- The ONE_OF_SEVERAL flags assume the user simulator could pick the alternative. I showed the alternative is valid and scores 0. I did not show how often a simulated user picks it.
- Retail tasks whose reward needs the NL judge (40 of 114) were not scored by the dynamic runs. Retail 16, 60 and 63 are flagged "likely" for that reason.
- Airline tasks with communicate_info were scored with tau2's substring scorer, not the default semantic judge. The airline 3 result applies to the substring scorer only.
- The airline and retail policy checks are heuristics on scenario text (for example, keyword matches for a health reason). They raise candidates for review, not verdicts.
- `make tau2-env` pins tau2 and three extra packages. tau2's own dependencies resolve at install time.
- I did not check the 2.0 multilingual or voice task variants.
