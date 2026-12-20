# How the verdict is computed and reported

## The model

`verdict.py` compares two options task by task. For each task it counts the attempts that met a
metric out of those decided, for both options. A statistical model (hierarchical logistic) treats
the tasks as a sample of the repository's work: each task has its own difficulty, shared by both
options, and the leader's advantage varies from task to task around a typical advantage. The
script reports:

- **Confidence the leader is ahead:** the chance, given these results, that the leader is really
  ahead on this repository's kind of work.
- **Gap:** the range the typical advantage falls in with 90% probability, in percentage points.
- **Within margin:** the probability that the leader's advantage is under the agreed margin.

Repeated attempts on one task count for less than new tasks, because the model separates
variation between tasks from variation between attempts. The priors are weakly informative and
fixed in the script, so the same runs always give the same numbers. Every confidence and interval
in a verdict comes from the user's own runs. When both options pass or fail almost every attempt,
differences look smaller in percentage points than they are.

When the options differ by only a few points, even many tasks may leave the answer too close to
call; that is a result, not a failure of the run.

## Measurement effort to offer

Offer these with the estimated cost of each (tasks × options × attempts at the measured or
estimated cost per trial), recommending one for the decision and budget:

| Choice | Tasks | What it can support |
| --- | --- | --- |
| Quick look | 3 to 5 | Cost and time; a quality call only when one option is far ahead, and often only "leaning". Usually "too close to call". An "as good as" claim only with a warning |
| Standard | about 10 | Quality calls when the gap is large; moderate gaps often end as "leaning" |
| Thorough | 15 to 20 | Moderate gaps, and "as good as" claims when the options really are close |

Three attempts per task is the default. More tasks narrow the answer faster than more attempts,
because results usually vary more between tasks than between attempts on one task. Below
`--min-tasks-within` compared tasks an "as good as" claim is still made, with a warning that it is
wrong more often.

For a result that is not a clear call (rule `leaning` or `too close`, or, in the trade-off run, no
difference detected on the metric the team named), offer:

1. **Report it** with what limited it, and recommend building more tasks with the coding-evals
   skill as the next step when more tasks could settle it (the default).
2. **Extra attempts agreed now**: a number of extra attempts per task for every option on the
   same frozen tasks, and its cost cap, run only if the first result is not a clear call. They
   help most when attempts on the same task often disagree. Running them after seeing results
   makes a wrong call slightly more likely, so the report says so (`--extended`).
3. **Pause and ask** with the result in hand.

## Judges

Judging can cost more than the agents' trials. Estimate it from a grader preview on recorded trials
before quoting it, since estimates made without one have run far low: the preview's measured cost
per attempt × tasks × attempts per task × options. Offer:

- **One judge**: cheapest. When its model family (models from one provider) matches an option's,
  follow [comparing](../../coding-evals/references/comparing.md) (*The judge*).
- **A panel** (the example judge's `[judge.panel.<name>]`, one member per family): each member
  costs about as much as one judge, so a panel of three costs about three times as much. Say how
  its scores combine (the median per criterion) and what happens when a member refuses.
- **A panel for code review only**, one judge for the report and process judges: most of the
  disagreement between families was on code review, which decides merge-ready.

Before freezing, unless coding-evals [calibration](../../coding-evals/references/calibration.md)
already checked it, run the code-review judge on each task's reference fix. When it asks for
changes on many of them, a strict merge-ready mostly measures the judge: offer a rubric change, or
`--merge-ready-allows-minor`, which counts a minor review request as merge-ready and reports the
strict count beside it.

## Decision settings

Each setting is a `verdict.py` option. You agree the margin and bars with the user before the
runs; the user chooses which metric decides and whether a cheaper option may win after seeing the
trade-off, starting from what they said before the runs:

| Setting | Default | Meaning |
| --- | --- | --- |
| `--decide-on` | none | The metric the decision rests on. Without it the report shows the trade-off and picks no option |
| `--guardrail` | none | Metrics on which trailing the leader is reported for that option |
| `--prefer-cheaper` | off | When a cheaper option is within the margin of the leader, choose it |
| `--margin` | 0.10 | The difference in rate the user would act on, as a fraction (0.10 is 10 points). A wider margin makes "as good as" easier to reach and less strict |
| `--bar` | 0.95 | Confidence for a clear call. Lower bars give more calls and more wrong ones |
| `--lean` | 0.80 | Confidence for "leaning", for guardrail notices and for a cheaper option being within the margin |
| `--min-tasks-within` | 10 | Below this many compared tasks an "as good as" claim carries a warning |
| `--warn-below-tasks` | 3 | A call on fewer compared tasks carries a warning; it is still made |
| `--merge-ready-allows-minor` | off | Counts a minor code-review request as merge-ready; the strict count is reported beside it |
| `--extended` | off | Records that agreed extra attempts were run after the first result |

The script applies the rule in its docstring and records its name in `verdict.json`
(`decision.rule`). When the user's choice does not fit these settings (for example a cost cap, or
time as the deciding measure), keep the trade-off run and state in your interpretation how the
user's choice applies to it.

## Reading the results

The report is `verdict.md` beside `verdict.json` and `card.svg`. Lead the chat summary with the
trade-off, one line per option or per way of scoring the attempts: what each option is best at,
with its confidence, and what it costs per attempt and in time. Then the user's choice and the
recommendation it leads to, then a short interpretation that someone who was not in the
conversation can follow:

- Whether a lead is spread across tasks or comes from a few (the *Task by task* table).
- What limits the result: the number of tasks, how they were selected, tasks or attempts left
  out and why, the judge that scored merge-ready, codebase fit and trustworthy, instruction
  files that favor some agents, and possible contamination when a source repository is public.
- What would change it: for example "about 10 more tasks would show whether the 8-point gap
  holds".
- Sensitivity checks, when one input could drive the result: score the same attempts again
  leaving one judge out, to see whether one judge decides it, or without a criterion that a
  single repository convention drives (a changelog entry, a formatting rule). Report each beside
  the main result, not as a correction.

Wording: state the task count and attempts with every confidence; write "no difference detected"
rather than "equal", and "the same observed rate" only for identical counts; write "on this
repository's tasks" rather than "a better model"; report a guardrail notice beside the headline it
qualifies. Add your interpretation to `verdict.md` under *Reading*.
