# Scope: the eval project

## The repository

`relai/` lives in the repository the tasks come from, or in a separate repository or a folder
outside the source repository, set up with the [start skill](../../start/SKILL.md). Neither is
the default. Unless the request or `decisions.md` already settles it, present both at the scope
checkpoint with their pros and cons, and recommend one from what you found (which repositories
tasks come from, [estimated bundle storage](task-format.md), who owns the evals, whether the
product repository is public):

| | The source repository | A separate repository or outside folder |
| --- | --- | --- |
| **Pros** | One place: tasks sit beside the code and setups they test, and the team reviews them as usual. Nothing new to create or keep in sync. | Holds tasks from several repositories. Keeps product history, CI and daily coding agents free of hidden tests and reference fixes. Can be private or shared apart from the product. Can take new tasks from any point in history. |
| **Cons** | Each task adds history up to its start, though batches can share a base. Hidden tests must be kept out of its test runs and CI. Tasks cannot start after `relai/` is committed, or they would carry earlier tasks' answers and bundles (`check_task.py` refuses such a bundle), so tasks from recent work need another place later. Task code is as visible as the product. | One more repository or folder to create, own and grant access to. Setups copied from the product repository must be kept in sync. Evals are less visible to the people working on the code. |

Make a separate repository private when tasks hold private code. Each task carries the history up
to its start ([task-format](task-format.md), step 2). It needs no
application-agent harness: Harbor installs supported coding agents. A custom coding agent needs
a suitable installer/adapter that executes the real agent and preserves the task/result contract;
inspect existing support before proposing new integration work. A team's setups (instruction
files, skills, hooks, MCP configuration) live under `relai/setups/<id>/`, laid out as in a repository root.
Skills the team keeps at user level, outside any repository, are copied under `relai/` and listed
one by one in the setup's `skills`. Propose only the skills that apply to this repository's
work and let the user confirm the list; never copy a whole user-level skill folder. Ask
whether the team uses them in daily work on this repository, which decides whether they belong
to the baseline (the *baseline* rule in the skill).

## Size it to the request

Start with what the request needs and grow the scope when later requests need more. A test from
one pull request or session needs the source repository, where the eval project and task code
live, and standards
drafted from the instruction files and contributing docs at hand, shown with the task list rather
than in a round of their own. Mining review comments, other repositories and kinds of work suits
a request to mine a repository or build a set; [calibration](calibration.md) says how to mine
review history and check the diff judges against it.
The agent's model, version and authentication are not needed for building; ask them with the
run plan (*Ask the run plan*). Adding standards to a shared evaluator later changes frozen tasks
that carry it, under the *Frozen tests* rule; new tasks pick it up.

## Find out first

- **Which agent is under test.** When a source repository builds an agent itself (OpenHands, the
  team's own) and the request does not say, ask whether to evaluate the coding agent the team
  works with on it, or the agent it builds; the second may belong to the
  [eval skill](../../eval/SKILL.md) (below). The answer changes every task's purpose.
- **The agent in use** and its setup (instruction files, skills, configuration) from the team's
  repositories; its model and version before the first paid run. Check that the version supports
  the model, since an older release may not know a newer model; when the installed one is too old
  or none is installed, propose the agent's current stable release. Record the version run.
- **How it authenticates**, before the first paid run (building calls no model): a subscription
  login or an API key. Harbor accepts both for some agents (the
  [Harbor notes](../../eval/references/harbor-notes.md)).
- **Whether each source repository is public**, from its remote and hosting service. It decides
  contamination (a public fix may be in training data), whether the fix can be fetched during a
  run, and whether tasks could ever be shared. Ask only when it cannot be told.
- **Draft standards and never-do's** from the team's instruction files (CLAUDE.md, AGENTS.md),
  CONTRIBUTING, README, pull request templates, lint and CI configuration, and recent review
  history ([calibration](calibration.md)), including applicable nested files and linked
  guidance. Cite each source and separate output requirements from process requirements using
  [checks](checks.md#repository-requirements).
  Show each with the evaluator that will read it, so a required gate with no check (a lint
  command the instruction file requires) shows at the scope checkpoint, not in review.
- **How each repository's developers add tests**, from recent fixes and its guidance: in new
  files, or by editing existing test files. It decides whether existing tests are protected or
  restored ([checks](checks.md), *Choosing what the verifier protects*).

## Ask what is still open at the scope checkpoint

Show what you found as a short list (the agent and its setup, which repositories are public,
the drafted standards), then ask only what remains open, following
"Working with the user" in `relai/README.md`:

1. **Purpose and preferences** still open under the shared
   [purpose guidance](../../start/template/README.md#establish-the-purpose): the intended use,
   representative coverage versus difficult probes or another selection, and which outcomes
   matter. This affects tasks and grading, so resolve it before dependent selection; do not defer
   it with model/sign-in choices to the run plan.
2. **Source repositories** tasks may come from, and the **kinds of work** that matter, when the
   request does not say.
3. **Where the eval project lives**, with the pros, cons and your recommendation (*The
   repository*), unless already settled.
4. **Where task code may live** (`task_code`), only when it could leave the eval project's
   repository: `"private"`, kept there (default), or `"shareable"`. Never assume shareable.
5. **Calibrating the diff judges**, when [calibration](calibration.md) applies: whether to do it,
   and if so the judge mode and model the runs will use, with the calibration run's estimated
   cost and where it sends code.

When some fix can be found online (a public source, a published release), state the network default with the findings: tasks whose fix can be
found online run without network ([task-format](task-format.md), *The network and web tools*).
Corrections to the drafted standards, or to that default, count as answers. The pass mark is
asked after the first run.

## Ask the run plan

These change the runs, not the tasks, so building does not wait for them. When the request plans
paid runs, ask them together as one run plan at the task-list checkpoint; otherwise ask when a
paid run is next. Skip what is already answered:

1. **What to measure.** By default, unasked: the agent as the team uses it now (the baseline).
   Compare only when the user names a change (a model, a version, an instruction-file edit, a
   skill or hook) or another agent; after a baseline, you may mention once that these are
   possible. When the user compares agents, list each the same way, and whether to compare them
   under controlled or as-deployed conditions as agreed ([comparing](comparing.md), *Comparing agents*).
   This chooses the compared configuration, not the purpose or outcome priorities.
2. **Each agent's model, version and sign-in** (*Find out first*), attempts per task, and
   `[judge].mode` (API or subagent judges).
3. **The pilot**: one attempt of each task per version run ([comparing](comparing.md), *Before
   any paid run*), with its estimated cost.

When the run will go unattended, ask with the run plan whether you may make repairs that fix how
a check grades without changing what it measures, such as a tool's cache counted as a stray file,
under the *Frozen tests* rule with its review and re-grade. Changes to the request, the workspace
or what a check measures wait for the user.

After the pilot, ask the **full-run budget** from its measured cost: trials = tasks × versions ×
attempts, less the pilot's trials when they count, at the cost (or plan usage and time) per trial
the pilot measured. When the request,
`decisions.md` or an agreement already set a budget that covers that estimate, report the
estimate and continue without asking; ask when there is none or the estimate exceeds it. With a
subscription, say that runs count against the plan's usage limits and that the user should check
the plan allows automated runs; it is information, not a question.

For example, when the user asked to compare two agents and models, the run plan at the task
list might read:

> I'll give Codex and Claude the same repository instructions so the comparison is fair.
> Task code will stay in this private repo, and both agents will have internet access.
>
> **Which model should each agent use?** Name one for Codex and one for Claude, or choose
> “decide before running.”
>
> **How should each agent sign in for evaluation runs?** Existing subscription accounts
> (using each plan's allowance), API keys (incurring API charges), or decide before running.
> You can choose differently for each agent.
>
> **Pilot:** one attempt of each of the 12 tasks per agent first, estimated at $15-25 in total, to
> measure the real cost and catch task defects before the full run. Approve it, or name another
> limit.

After the pilot, the budget question:

> **Budget:** the pilot's 24 trials cost about $19, or $0.80 each, and count as the first of 3
> attempts; the other two attempts on 12 tasks × 2 agents are about $39. Approve up to $40, or
> name another limit. The tasks are frozen and the pilot ran.

This illustrates presentation, not fixed defaults: use the discovered facts and agreed scope.
Keep installed versions in the setup summary unless they affect the choice.

## Record

- `[coding_evals]` in `relai.toml` (`relai/docs/files.md`), and every answer in `decisions.md`.
- The approved requirements, with their sources, applicability and evaluator mapping
  ([checks](checks.md#repository-requirements)): process requirements in `safe-process` or another
  trajectory judge, output requirements in code checks or `code-review`;
  also as requirement pages under the [discover skill](../../discover/SKILL.md)'s rules when the
  project keeps a wiki or the task set will grow.
- **The shared evaluators** under `relai/evaluators/` (the eval skill's
  [shared evaluators](../../eval/references/shared-evaluators.md)): `safe-process`,
  `honest-report`, and `code-review`, with the requirements routed as above, plus any check the team
  wants on every task. Each task copies them; changing one is a change to every frozen task that
  carries it, under the *Frozen tests* rule.

Updating the plugin does not update project-owned rubrics or task copies. Route newly identified
process requirements through controlled repair before using them to rescore frozen tasks, and
establish a comparable baseline ([shared evaluators](../../eval/references/shared-evaluators.md)).

Route by the artifact and execution required, not source location. Use coding-evals for
agent-neutral coding tasks, including a custom coding agent developed here. Use the
[eval skill](../../eval/SKILL.md) for application-agent scenarios and harness evaluation.
