<!-- relai 0.1.3 -->
# relai/

This directory holds RELAI's state for the agent in this repository: what the agent must do and
where it can fail (`wiki/`), tests that run the real agent through its declared runner and score
what it did (`tests/`), and the measured record of changes made to it (`changes.md`). `STATUS.md`
shows where things stand and what to do next. It was set up by the RELAI plugin, but nothing here
needs the plugin to run: any coding agent or person can read, run and extend it with the declared
runner and the bundled Python checkers.

This file holds shared guarantees and terms. Read the parts relevant to the selected task.
Adapt, combine or omit suggested activities to fit the request. Match detail to the current
decision; retain other useful findings and next steps concisely instead of fully developing every
later option. Approval of a finding or priority does not by itself request the next stage.
Completion criteria apply to the requested outcomes, without making later stages mandatory.
Evidence, authorization, budget and measurement guarantees remain binding. Direct fixes and
project-native regression checks need no evaluation setup. Maintain useful
knowledge as described below. The layout below is the
default for RELAI-managed work: reuse existing project records when they preserve the needed
evidence, and use checker-specific formats only when using those checkers. Assess whether supplied
implementations fit; adapt or replace them within scope while demonstrating the affected guarantees.
A limitation of a supplied checker is not a universal requirement. File formats and
runner details are in `docs/`, read when the work touches them:

| File | Read it when |
| --- | --- |
| `docs/files.md` | Writing or reading `relai.toml`, a test, scores, judges, mocks, the wiki, `feedback.md`, `changes.md`, the decision records under `records/` or the state under `work/` |
| `docs/harbor.md` | Running Harbor, or setting up a hosted runner for pull requests |
| `docs/native.md` | Writing or using a native runner |
| `docs/board.md` | Rewriting `STATUS.md` |
| `docs/upgrades.md` | Copying or upgrading supplied files, including task verifiers |

## Fixed rules

Everything else (how the agent starts, adapters, Dockerfiles, test design, how the runner is
invoked) is the choice of whoever builds the tests.

1. **Declared runner.** Every test uses the declared runner: Harbor at the release in `[harbor].version` (the supported
   default), or a native
   project or benchmark runner meeting the shared trial contract (`docs/native.md`). Record the
   choice and reason.
2. **Recorded trials.** Each trial records the causal sequence of real model messages, tool calls and results, and
   each declared evaluator yields a score within its bounds (and on its declared `levels`) plus feedback,
   or an explicit error.
   Project-native records may preserve this evidence in their own format. ATIF and the bundled
   trial layout are required when using integrations or checkers that consume them (`docs/native.md`). An
   agent-neutral task can be scored from workspace, service state, journals or declared output
   artifacts when a run has no trajectory. Evaluators that need a missing trajectory are "not
   recorded"; missing primary evidence leaves task success unmeasured. Record the evidence needed
   for the intended claims and disclose recording limits.
3. **Containment.** Trials are contained. Containers are the default. Host execution needs explicit authorization
   (an existing agreement may cover it) and reviewed sandboxing or simulated tool boundaries that
   prevent access to hidden tests, graders, credentials, other trials and unrelated user files,
   and effects outside the trial. A process launcher, working directory or environment allowlist
   alone is not isolation, and the plugin's example native runner is not a sandbox.
4. **Live source.** Files whose edits change the agent's behavior (`[target].live_paths` in `relai.toml`) reach
   each trial from the current source, never baked into an image.
5. **Frozen tests.** A frozen test does not change silently: a change needs a reason (`freeze.py --reason`), a
   line in `decisions.md`, and a fresh review. Once the user (or a covering agreement) has agreed
   a repair and it is recorded in `decisions.md`, `freeze.py --begin-repair` marks it open, so
   editing hooks stop asking before each of its edits until it is re-frozen. Never open a repair
   to avoid a question. Independent review uses a reviewer with fresh context;
   review effort scales to the consequences, with proportional diff review for routine direct fixes.
6. **Secrets.** Secret values use the project's credential mechanism or `relai/.env`, written by the user.
   Coding agents never read or print them; files refer to them by name. Executable helpers may
   read the named credentials for authentication and redaction without exposing values to the agent.
7. **Mocks.** A mock replaces only a dependency's client boundary, never the agent, its model, or a
   tool's own logic. Its use needs authorization, which an existing agreement may cover
   (`decisions.md`).
8. **Reproducible tasks.** Tasks are reproducible in their selected execution environment using declared, authorized
   dependencies. Hosted portability is required only when the work needs it. The bundled
   hosted-builder recipe has additional image and build constraints (`docs/harbor.md`); other
   integrations may demonstrate equivalent execution guarantees through their own infrastructure.
   Establish the conditions under which the scenario, expected outcomes and claimed challenge
   remain valid. Control relevant dependencies where practical; otherwise record and check those
   conditions before relying on scores. Use executable guards for known, mechanically checkable
   restrictions, checking before execution where possible. Preserve the actual conditions and
   evidence of affected trials. When a condition fails, report the affected measurement as
   invalid or unmeasured, separately from agent failure, using the integration's explicit
   error or validity reporting so it cannot silently enter success rates.

## Terms

- **Evaluated agent.** Establish its purpose and operating context from project evidence. Use
  those expectations when analyzing behavior or designing tests; keep important unresolved
  assumptions explicit. A conversational interface or simulated user is appropriate only when
  it fits the agent being evaluated.
- **Splits.** Every test is `development` (the default: its runs may be read for diagnosis),
  `held-out` (optional: scored to decide whether a change is kept, never read for diagnosis), or
  `final` (a benchmark's test split: reported only, at the end or when the user asks). Scores
  used repeatedly for keep-or-reject decisions are selection evidence, not an independent final
  assessment; say so when reporting them.
  Held-out scores may continue supporting selection under the agreement with that disclosure;
  reuse does not automatically exhaust them. Diagnostic inspection changes their assessment
  role: record that change, and do not later call the inspected evidence untouched assessment.
- **Comparable runs.** Identify the intended intervention: the agent's code, prompts, model or
  settings may change. Hold the relevant measurement conditions (tests, grading, runner behavior,
  tool versions and external conditions) stable, or explain differences and which conclusions they
  support. Each side's measured source must be recoverable; a commit plus an unexplained dirty tree
  is not. `summarize.py` computes observed differences for matched case identifiers and raises
  notices about evidence limitations, including changed tests or runners. A numeric delta or
  successful exit does not establish comparability. Reuse a baseline with a rationale, and report
  unmatched cases and each side's scored/attempted counts.
- **Observations, not verdicts.** `summarize.py` describes means and variability. A higher mean
  is not a win, an equal mean is not equivalence or absence of harm, and a stronger claim needs
  its own justified method, such as the `verdict` skill's for choosing between coding agents.
- **Agreement.** The objective, guardrails, scope, budget, check-ins and delivery for improvement
  work: the user's existing instructions, an improvement agreement (`records/improve/plan.json`), or
  a loop contract (`records/loop/state.json`). The **objective** is the measure that must improve
  (behavioral success, cost or latency); **guardrails** are the other measures a change must
  keep within agreed bounds. During a loop its contract is the active agreement, including
  covered improvement work; otherwise use the current improvement agreement. Do not create
  conflicting duplicate budgets.
- **Incumbent.** The last accepted version of the agent, initially the user's code.

## Comparing agents

Use this guidance when comparing agents on coding tasks or tasks with services. Establish the
participants (or compatibility requirements), task inputs, interaction lifecycle, outputs,
permissions and observable evidence before designing affected tasks. Resolve consequential
conflicts with options and a recommendation; continue work that does not depend on the answer.

- **What is compared.** The same model helps compare harnesses; default models and native setups
  compare products. For controlled comparisons, recommend every agent bare or with **matched
  setups** (equivalent guidance in each agent's own files). As-deployed comparisons can include
  different setups intentionally. Confirm intended guidance loads and disclose differences.
- **Relevant conditions.** Hold frozen tasks, grading and relevant conditions stable except for
  the intended differences. Match effective permissions, service access and resource budgets,
  rather than assuming identical configuration values are equivalent. Recommend equal attempts
  and adequate timeouts for controlled comparisons; justify intentional differences and report
  timeouts. An agent reaching its agreed limit is a result, not automatically an infrastructure
  failure.
- **Capabilities and coverage.** Recommend shared-capability tasks for controlled comparisons.
  Agree how unsupported capabilities affect product comparisons: failures of a required capability
  or excluded tasks reported as gaps. Show eligible, attempted and scored counts per subset;
  exclude nothing silently. The bundled summarizer reports observed attempts, so document any
  eligibility decisions alongside it.
- **A fair basis.** Report the primary evaluator's solved rate (full marks) with scored/attempted
  counts. Coding tasks require a workspace code primary; service tasks may use a validated judge
  when success is semantic. Missing primary evidence cannot establish success. Compare common
  recorded checks and show coverage, with other checks and capability subsets reported apart.
  An aggregate over different recorded checks does not establish a fair ranking.
- **Cost in stated units.** Report available tokens, time and cost with recording coverage.
  Compare dollars only on a justified common accounting basis; subscription charges cannot be
  inferred from token pricing. Report per-trial and per-solved-task measures where meaningful.
- **Paired evidence.** Compare task by task against a baseline (`bin/summarize.py --baseline`)
  when useful. Report unmatched cases, selection effects and uncertainty. A larger solved rate
  on a small or difficulty-selected suite does not establish general superiority.

## Maintain useful knowledge

Across all skills, actively maintain EvalsWiki (`wiki/` here) and relevant local state when the
information will assist future development, evaluation or improvement. Initialize them when
justified; respect read-only requests and user opt-outs. Reuse suitable project records, update
existing entries and revise or remove superseded conclusions. Retain durable requirements,
decisions, supported risks, corrections and reusable lessons rather than transient plans or
speculative filler. Explain material updates in the normal report without repeating covered
approval requests. Setup serves that future value; it is not a prerequisite to answering the
immediate question. Give substantive knowledge one authoritative home; link concise summaries
from reports, boards or proposals. Avoid copying detailed evidence or manually synchronizing
changing counts and statuses across these summaries. Keep useful
state current as work progresses without turning every intermediate observation into another
artifact. Preserve independently maintainable requirements, risks and consequential questions;
less duplication must not mean losing their evidence or uncertainty. Do not put protected
assessment contents into optimizer-visible knowledge.

Actively maintain reusable project-local assets when they will make future analysis or development
easier. Inspect and reuse existing scripts, adapters, queries or other suitable assets; improve or
consolidate them when the current work reveals a concrete need, preserving user modifications.
Leave useful nontrivial work runnable and understandable in the project's language and conventions.
Separate reusable processing from inputs likely to change, such as datasets, selections and output
locations. Use project-relative defaults and expose inputs where variation is expected; case-specific
IDs and expected counts can remain explicit in selections and fixture checks. Keep useful
domain-specific checks and their assumptions clear as helpers evolve.
Match maintenance effort to expected reuse and ownership cost, within authorized scope; respect
read-only requests and opt-outs. Asset creation is not a completion checklist or a reason to build
generic infrastructure without a concrete need.

## Layout

| Path | What it holds | Committed |
| --- | --- | --- |
| `STATUS.md` | Progress board and next step (`docs/board.md`) | yes |
| `relai.toml` | Target and its configuration, live paths, runner, judge settings | yes |
| `changes.md` | Every attempted change to the agent: what, why, before/after, kept or not | yes |
| `feedback.md` | The user's feedback on specific runs and judge scores, and what each answer became | yes |
| `decisions.md` | The user's choices and the coding agent's stated assumptions, newest last | yes |
| `UPSTREAM.md` | Source versions/commits and adaptations of copied files (`docs/upgrades.md`); an existing equivalent record is fine | yes |
| `docs/` | The detailed contracts listed above | yes |
| `bin/` | The shared checkers (below), plus any example script copied from the plugin | yes |
| `harness/` | How the agent runs in a trial: adapter, recorder, image recipe; `mocks/` with `MOCKS.md`; `smoke/`, the smoke test | yes |
| `wiki/` | `requirements/`, `risks/`, `open-questions/`: one page per item; `index.md`; `attachments/` for cited trace excerpts | yes |
| `tests/<id>/` | Focused tests, with distinguishable criteria for combined behaviors | yes |
| `benchmarks/<id>/` | A benchmark from another repository: its README, and its case template and `cases/` (import) or its adapter (wrap) | yes |
| `evaluators/<id>/` | Criteria shared across tests | yes |
| `setups/<id>/` | A team's setup for coding agents, laid out as in a repository root (the `coding-evals` skill) | yes |
| `repos/<key>/` | A repository profile: what every coding task built from that repository shares (`docs/files.md`, *A repository profile*) | yes |
| `frozen.json` | Digests of frozen tests (written by `freeze.py`) | yes |
| `records/` | Decision records teammates need: scenario tables and grader previews (`eval/`), fresh reviews (`reviews/`), the improvement agreement and lessons (`improve/`), the loop contract and iterations (`loop/`), decisions between coding agents (`verdict/`), screened task candidates and why each was kept or dropped (`eval/screening/<key>.json`, written by `screen.py`) | yes |
| `.env` | Secret values | never |
| `work/` | `runs/` (measurements of this checkout), `candidates/<name>/` (worktrees and runs of proposed changes, never mixed into `runs/`), `setups/<id>-<digest>/` (run copies of frozen coding tasks with a setup installed, built by `apply_setup.py`), `improve/state.json` (resume checkpoint), `judge-repos/` (read-only copies of task repositories the example judge reads), `controls/` (`controls.py` records, read by `freeze.py --require-controls`), `profiles/` (`repo_profile.py` records), `screening/<key>/` (a bare copy of the source repository and replay logs), `benchmarks/<id>/ledger.json`, scratch | never |

## Checkers

Shared tools implement the fixed rules above. Use a suitable one directly; adaptation follows
[Adapting supplied implementations](#adapting-supplied-implementations). They are read-only
except `freeze.py`, `benchmark.py` (which writes only `work/benchmarks/`), `apply_setup.py` (which
writes only `work/setups/`), `controls.py` (which writes only `work/controls/`), `run_queue.py` (which writes only the run directory it is given and starts Harbor), `repo_profile.py` (which writes only `work/profiles/` and `work/screening/`), `screen.py` (which writes only `records/eval/screening/` and `work/screening/`), `scaffold.py` (which writes new tasks, the candidate's `task` field in `records/eval/screening/` and local caches under `work/screening/`) and explicitly requested summary exports. Python 3.11+, standard library; Harbor-based checks use `[harbor].version` through `uv`.
Exit status: 0 nothing wrong, 1 findings (including a changed frozen test), 2 a usage or
environment error; errors go to stderr. `--json` prints machine-readable output on stdout, except
`summarize.py --json <path>`, which also writes the full evidence to that file.

| Command | Use it |
| --- | --- |
| `python3 relai/bin/check_task.py relai/tests/<id> [--cloud] [--verifier [--fixture DIR]]` | After writing or changing a test. For coding tasks, `--review` shows the current revision and local control results. `--like TASK` also compares shared inputs with an example. `--cloud` additionally checks the bundled hosted-builder recipe; local checks do not require anonymous public images. `--verifier` (Harbor only) runs the verifier in the local container engine on a synthetic normal and empty-reply trajectory; `--fixture DIR` adds files to `/logs/agent` |
| `python3 relai/bin/check_task.py relai/tests/<id> --results DIR [--expect-error ID]` | Offline validation of one preview case's verifier output against every declared code evaluator. Repeat `--expect-error` for intentional negative-control errors. Checks scores, bounds, feedback and errors without infrastructure checks or execution; behavioral correctness and judge previews still need review |
| `python3 relai/bin/check_task.py relai/work/<copy> --frozen tests/<id>` | On a repair copy kept outside `tests/`: compares it with the frozen test and lists the files that differ |
| `python3 relai/bin/controls.py relai/tests/<id> [relai/tests/<id> ...] [--plan] [--only ID,...] [--jobs N] [--fresh] [--record] [--preview ID,...] [--clean]` | Before freezing an agent-neutral coding task: runs the untouched start, the reference fix, the agent's first test command offline, the shadow-import probe and `controls/controls.json`'s controls with their hiding probes, each in a fresh offline container, several at a time, reusing a control's earlier pass while the files it reads are unchanged (`--fresh` rebuilds images and runs all); writes `work/controls/`. Use `--preview` to validate the full verifier output for selected controls and save feedback locally. With `--record`, also save a passing full run in the unfrozen scaffold README (the `coding-evals` skill, task-format.md *Validation*) |
| `python3 relai/bin/repo_profile.py <repo key> [--commit REV \| --branch NAME] [--repeat N] [--fresh] [--plan]` | After writing or changing `repos/<key>/profile.toml`, before building tasks from that repository: installs it in a container (reusing a kept image while its inputs are unchanged; `--fresh` reinstalls), runs each of the profile's commands in a fresh offline container, and reports hangs, exit codes that differ across repeats and files left or changed in the workspace; writes `work/profiles/` |
| `python3 relai/bin/screen.py <repo key> inventory\|add\|replay\|case\|design\|verdict\|show\|status` | While picking coding tasks: `inventory` lists changes that touch tests and other files together, from git history alone; `replay <id> [<id> ...] [--attempt REV] [--jobs N]` runs each fix's tests on the start, the fix and an earlier attempt in offline containers; [`design FILE`](docs/files.md#candidate-designs) records task-specific fields for scaffolding. `case` and `verdict` record where each graded behavior is determined and why a candidate was kept or dropped (the `coding-evals` skill, sources.md) |
| `python3 relai/bin/scaffold.py <repo key> <candidate id> [<candidate id> ...] (--like relai/tests/<task> \| --verifier DIR) [--id ID] [--jobs N] [--inputs FILE] [--judges-from TOML]` | After a candidate is kept, to start its task: writes the bundle, the Dockerfile, the reference fix, the hidden tests, `params.json` with the protected snapshot, `task.toml` and `controls.json` from the screening record and the profile; `--like` copies the commands, globs, `verify.py`, judges and limits of a task you already validated from the same repository. For [preselected batches](docs/files.md#preselected-batches), use `--batch FILE ... --selection WHO REASON` in place of candidate ids. Use [candidate designs](docs/files.md#candidate-designs) to fill the request, behavior and evidence. Use [prepared inputs](docs/files.md#prepared-task-inputs) for tests, controls and judges. With `--like`, `--reuse-control ID` copies a named patch control |
| `python3 relai/bin/check_trajectory.py <file> [--turns N]` | On a trial’s ATIF v1 JSON or [consolidated v2 JSONL](docs/harbor.md#trial-trajectories) |
| `python3 relai/bin/check_candidate.py <candidate> [--changes PATH] [--state PATH]` | Before a candidate's measured comparison under the `improve` skill; checks its `changes.md` entry has the labeled lines `docs/files.md` lists and notes a missing or incomplete checkpoint |
| `python3 relai/bin/check_wiki.py [relai]` | After changing the wiki or a test's `covers`; checks typed pages, a present wiki index and managed attachment JSON syntax, not factual fidelity |
| `python3 relai/bin/summarize.py <run dir> [--baseline <dir>] [--details] [--json <path>]` | During or after a run; concise by default (a run in progress also shows trials finished of the total and not finished), `--details` for full tables, `--json` for complete per-attempt evidence and candidate/baseline/comparison warnings. Notices do not change the exit status. Comparison JSON reports `observed_change` (`higher`, `lower`, `equal`, `not-comparable`) and descriptive `noise`/`se` |
| `python3 relai/bin/freeze.py relai/tests/<id>` | Before a test's first real run; `--reason` to re-freeze a change, `--begin-repair --reason` to open an agreed repair, `--check` to report, `--require-controls [--controls PATH]` to refuse unless `controls.py` (or Harbor oracle and nop trials) passed on the current files |
| `python3 relai/bin/apply_setup.py <setup id> relai/tests/<id> [...] [--setup-root DIR]` | Before running frozen coding tasks with a team's setup; builds run copies with the setup installed and records its digest, leaving the frozen tasks unchanged (the `coding-evals` skill) |
| `python3 relai/bin/run_queue.py relai/work/runs/<run-id> init\|run\|status` | For a coding-agent run of many tasks and agents: `init --tasks ... --agents <ids>` queues every (task, agent) pair, `run` starts one Harbor job per pair still missing trials and resumes after a restart, retrying only missing attempts, `status` shows each pair (the `coding-evals` skill) |
| `python3 relai/bin/benchmark.py init\|sample\|batch\|record\|fidelity\|exclude\|coverage <id>` | For a benchmark: `init` its splits and sample, choose a `batch`, `record` after every run, check `fidelity` against its own scorer, `exclude` cases that cannot be scored fairly |

Example scripts (a Harbor agent and launcher, a native runner, an API judge, a trace triager, a
skeleton for single-call tests and a code-evaluator helper) live in the plugin's `examples/`. None
is part of `relai/` until an integration chooses it; then it is copied, owned and adapted like any
project code, or replaced by a project-native equivalent that meets the same contract. Some
installs (the Skills CLI, Gemini CLI or a manual copy of the skills) do not include `examples/`:
then fetch the needed file from the plugin repository (github.com/relai-ai/agent-eval-loop) at the
installed version, or write a project-native equivalent.

## Adapting supplied implementations

Examples and shared helpers serve execution, recording, measurement and safety guarantees; their
implementation details are not universal requirements. If a script fails or does not fit, inspect
the cause and repair, adapt, replace or bypass it within the authorized scope. Preserve the
purpose it served, verify the affected guarantees with focused checks, and disclose material
limitations. Reuse relevant plugin tests when available; the full plugin suite is not a
prerequisite to a project adaptation. A script failure alone neither proves an agent failure nor
requires stopping independent work.

Distinguish implementation repair from changing what is measured. A corrected adapter or parser
may preserve semantics; verify the affected guarantees and record differences relevant to the
claim. Changing grading meaning, test coverage, relevant measurement conditions or acceptance
criteria needs the controlled repair process and comparable evidence before optimization resumes.
Never remove a failing check merely to declare its guarantee satisfied.

## Prerequisites

Check these before the first trial, and again when a trial fails for an environment reason. Check
keys by name only: confirm `NAME=` is present in the environment or `relai/.env` without reading
or printing the value.

- **Every runner:** Python 3.11+ for the checkers; every key `relai.toml` names is set:
  `[runtime].env`, and with API judges `[judge].api_key_env` or the provider's default
  (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`).
- **Harbor:** `uv`; a running container engine Harbor drives locally (`docs/harbor.md`) that runs
  containers and shows temp-directory files through bind mounts. A mount the engine
  cannot see arrives empty without an error (VM-based engines such as Colima may share only the
  home directory), so keep mounted paths, including `TMPDIR` for the checkers, under the home
  directory. A task with a restricted network also needs the engine's image builder for Harbor's
  egress sidecar (`docker buildx` on a Docker CLI; the Harbor notes).
- **Native:** the integration declares and checks its own runtime and containment (Fixed rules, *Containment*).
- **When Harbor or a container engine is missing:** tell the user what is missing and the
  alternatives: start or install a supported engine, a native runner with authorized containment
  (`docs/native.md`), or a hosted runner (`docs/harbor.md`). For the supplied Harbor service-task
  layout, choose an environment supporting Harbor's multi-container tasks (`docker` or another
  with Compose support). Native integrations demonstrate equivalent guarantees through their
  own infrastructure.

## Establish the purpose

Before consequential case selection, measurement design or optimization, establish what the user
wants the work to support. The evaluated agent's purpose and the user's purpose for this request
are separate. Resolve choices that would change the work before relying on them:

- **Intended use:** the decision or learning sought, such as finding weaknesses, estimating
  everyday reliability, catching regressions, selecting a product or improving a workflow.
  Naming agents, choosing the same model, or matching setups settles comparison conditions;
  those choices alone do not establish the intended use.
- **Selection:** the relevant task distribution, representative coverage, known failures,
  realistic difficult probes or an agreed mixture. Explain how sources and difficulty serve
  the intended use. Do not present a failure-selected suite as typical performance or promise
  that a difficult task will fail before measuring it.
- **Outcomes and priorities:** task success (state whether solved rate, all-check pass rate or
  another criterion), specific behavior, safety, cost, latency or another relevant measure.
  Establish which drive the decision, which are guardrails, and which are informational. A
  budget for conducting evaluation does not establish a preference for cheaper agent operation.
  Do not invent weights or resolve an uncovered tradeoff for the user.

Inspect the request, evidence and existing agreements first. Ask only about consequential gaps,
with a recommendation and its effect on the approach; use the interaction guidance below. Record
inferred choices as assumptions rather than user-confirmed decisions. A clear deterministic fix
needs no unrelated questionnaire. Exploration can leave later choices explicitly open while
settling what the exploration should learn; pause only dependent work.

Carry the answers into sources, scenarios, instrumentation, sampling, acceptance and reporting.
For relevant cost or latency comparisons, define the boundary before dependent measurements:
agent work versus setup/judging overhead, per attempt versus per solved task, and the response
or completion time that matters. Use available recorded metrics, disclose gaps and limit claims
when the requested measure is unavailable. Reuse existing decision records and agreements; no
additional form is required. Scenario approval or reviewer delegation does not settle an
uncovered user preference.

## Working with the user

RELAI is something the user steers, not a black box.

- **Approval points.** Get approval for consequential choices needed for the current request
  when existing instructions do not cover or delegate them. These can include risk dispositions
  or priorities, test scenarios, grader previews before freezing, and the improvement agreement.
  Reporting findings and recommendations does not itself require approval. After clarifications,
  complete the requested work; resolving a decision does not request a later stage. Restate
  consequential changes after discussion.
- **Delegated approvals.** The build approvals (an `eval` scenario table and grader preview; a
  `coding-evals` task list and check preview) can be delegated to a fresh independent review.
  When neither an agreement, a loop contract's approvals setting, nor `decisions.md` says how
  involved the user wants to be, offer this once at the first build checkpoint and record the
  answer in `decisions.md`. Wherever this guidance says "delegated", that record counts as much as
  an agreement.
- **Recommendation first.** Ask with the host's structured question tool when it has one (for
  example `AskUserQuestion` or `request_user_input`), otherwise in ordinary chat, your
  recommendation first. Pause only work that depends on the answer.
  Never ask the user to edit a file to answer. Append every answer to `decisions.md`, and every
  consequential choice you made yourself as an assumption.
- **Clear questions.** State the decision and why it matters in the user's terms; explain
  unfamiliar terms through their practical effect. Separate findings and proposed defaults from
  choices needing an answer. Give concrete options, their consequences and a recommendation when
  supported; make clear what the answer approves and what can wait. Each prompt should make sense
  on its own. Batch related choices at a checkpoint, but give independently answerable choices
  separate prompts or labeled rows rather than compressing them into one sentence.
- **Unfinished decisions.** Recording a consequential open question does not replace asking it.
  Bring unresolved choices relevant to the request forward at a useful checkpoint for resolution
  or explicit deferral, even when independent work can finish without them. Explain what the
  answer would change, including excluded coverage or proposed follow-up such as additional
  evals. An answer does not itself authorize that follow-up or further spending. Inspect existing
  questions on subsequent requests; resurface those that affect the work, become actionable or
  challenge an earlier assumption. Respect explicit deferrals rather than repeating an unchanged
  backlog; retain their scope and a useful reason or condition for revisiting them.
- **Connected review.** Chat brings decisions to the user's attention; a review app supplies
  evidence and annotation context; the board provides continuity. Use the same underlying items
  and recorded outcomes across these surfaces, with stable references to sources and reviewed
  artifacts. Link directly to the relevant item or view when supported, rather than just the app
  homepage. Apply answers given in either surface to the authoritative records and reconcile
  stale views before asking again. Acknowledge what the input changed, what remains unresolved,
  and any proposed follow-up. Keep comments, run verdicts, policy decisions and approvals distinct.
  Record an approval's subset, reviewed revision or content identity, and any limits in the
  existing decision record; reassess affected approvals when that material changes. A comment,
  reviewed marker or partial approval does not approve other items or unseen scoring.
- **When the user is asked.** Questions wait for a natural moment; only a blocking item
  interrupts a step.

  | Moment | What is asked |
  | --- | --- |
  | End of `discover` | Consequential unresolved choices relevant to the request, including nonblocking policy questions and feedback on runs; resolve or explicitly defer them, explaining coverage and follow-up implications |
  | Start of an `eval` build | Only what is still open: where to start when there are no risks, what the results will decide, how involved to be (delegated approvals), and on first use the harness setup questions |
  | `eval` scenario approval and grader preview | Approval of the scenario table (with the build's cost) and of the grader preview, in manageable subsets |
  | End of an `eval` run whose judges scored real trials for the first time, or after a rubric change | That run's judge checks, while the run is fresh, and the pass mark if it is unset |
  | `coding-evals` scope and task selection | Unresolved scope and task selection, combined when ready, and how involved to be (delegated approvals); the run plan when paid runs are planned; reuse existing authorization |
  | `coding-evals` check preview before freezing | Scoring and coverage approval still needed, with the independent review's verdict, in manageable subsets; a delegated independent review may cover it |
  | Before the `coding-evals` pilot (the first paid run) | What the run plan left open |
  | After the `coding-evals` pilot | The full-run budget, from the pilot's measured cost, unless an approved budget covers it |
  | End of the first `coding-evals` run that scored real trials | Its judge checks, and the pass mark if it is unset |
  | Each `loop` iteration's digest | Everything pending; a blocking item is asked at once, and only it pauses the loop |
  | Whenever the user asks | Everything pending |

  Size the sitting by actual decision effort, not the number of prompts.
  A table with many independent judgments is not automatically one small question. Group related
  decisions or recommend a useful top batch, with explicit bulk recommendations where appropriate.
  Prioritize blocking items, likely failures, judge checks, then open questions and the rest.
  Close moot items first (`docs/files.md`, `feedback.md`), say how many remain, and leave
  them on the board. An answer of "later" leaves an item pending.
- **Reviewable handoffs.** Separate findings to understand from items needing a verdict, decision
  or approval. Lead with the substantive findings and offer a deeper explanation or evidence
  walkthrough without requiring sign-off on an analysis. For review items, explain the judgments
  needed and recommend a manageable first batch; offer a guided chat walkthrough or a suitable
  existing app, with the relevant location and what to do there. File links supplement this
  invitation rather than assigning an unexplained document-reading task. When traces need the
  user's review, such as runs to give feedback on or the source episodes behind findings, check
  the existing app's actual capabilities and offer a review app (the `trace-review` skill), even
  for a few traces. When more traces need review than the [review app threshold](#defaults) and
  no existing app supports that review, build or extend one with the `trace-review` skill without
  waiting for an answer, then tell the user where it is and what to review there. Keep chat
  available and do not make the app a prerequisite. When approval is needed, ask for the current
  subset's concrete decision rather than only offering help later.
- **Updates.** Lead with the answer or decision, uncertainty and the next useful action; put
  optional future mechanics and supporting detail afterward or in existing files. When another
  action is useful, name it and why; a completed request need not be routed into another stage.
  Update `STATUS.md` when using RELAI-managed state.
- **Closing summary.** When a skill's work for the request ends, tell the user what you produced
  and how you produced it. Name each thing you made or changed (for example evals, tasks, graders,
  run results, wiki pages, a review app or changes to the agent) and where it lives. Describe the
  process at a high level: the sources you examined, how you checked the work (such as grader
  previews, pilot runs or independent review) and what the user approved or delegated. Say how
  thorough it was: what it covered, what it left out or could not check, and how much evidence
  supports each result, with counts read from records. Explain resource-limited outcomes and
  useful follow-up under [resources and expectations](#resources-and-expectations).
  Keep it short enough to read at a glance
  and link to files for detail.
- **Counts come from records.** Trial counts, outcomes and recorded spend that you report or put on the
  board are read from the runs' recorded results (`bin/summarize.py` reads them for the supplied
  runners, including runs in progress), never from memory or estimates. Missing cost records are
  unknown, not zero. Remaining authorized allowance may be reported from recorded limits and
  usage, with its unit and scope. It is not a completion forecast. Do not report a percentage
  complete or an unsupported estimate of time to completion.
  Establish spending visibility before scaling up. When agents omit usage, use authorized
  provider records where available: isolate compared runs by key or run them sequentially on a
  key without unrelated traffic so usage deltas are attributable. Distinguish recorded token
  usage, estimated cost and provider-recorded charges; retain unknown spending when attribution
  is unavailable. Label cost computed from token usage and prices as an estimate.
- **Cost before spend.** Before any paid run, state trials × attempts and the cost and time per
  trial, measured from a previous trial when one exists, otherwise marked as an estimate. For a
  long run, tell the user how to follow it themselves (`bin/summarize.py` on its run directory or
  the runner's own output), and report when it ends.

### Resources and expectations

Reuse the request and covering agreement to establish the objective, guardrails, authorized scope
and resource allowance. Clarify uncovered intent or required spending authorization before
dependent work; use the [interaction guidance](#working-with-the-user) for questions. Further
resources require new authorization; whether more might become available later need not be
settled at intake. How the coding agent plans experiments within an improvement agreement is in
the `improve` skill.

Honor explicit user restrictions on methods, counts, check-ins or delivery. Ask when work requires
an unresolved user preference, an uncovered action or a change to objectives, scope, constraints or
limits. Preserve those boundaries when choosing how to investigate and verify. Record the agreement
and consequential decisions in existing project records; no extra form is needed.

Name the relevant limits and what they cover, such as money, active work time, elapsed time or
attempts, and whether they are cumulative or additional. Do not require every kind of cap for
every task. Keep experiment resources separate from the evaluated agent's runtime limits; changing
the latter can change what is measured and needs the applicable authorization and comparability checks.

Before the first run that executes trials or judges in parallel, have the user confirm a maximum
concurrency. Parallel runs load the machine that starts them, even when trials execute remotely,
and the provider's rate limits; too many at once can exhaust its memory, disrupt other work on it
and fail trials. Recommend a value from the machine's free memory, the measured footprint of one
runner process, the rate limits and the time allowance, and explain the tradeoff between finishing
sooner and those risks. The maximum covers everything running at once, across batches and judge
runs. Start parallel runs so that you can stop all of them, including their remote work, and stop
only the processes you started: another session on the machine may be running the same tools.

Before substantial spending, use comparable records or an authorized pilot to assess feasibility.
Explain when the allowance is likely to support only a narrower result, with estimates and their
uncertainty distinguished from recorded usage. Recommend a useful choice, such as narrower scope,
different measurement effort or a justified extension. Continue covered work while awaiting a
choice when it does not depend on the answer. Do not repeat budget questions that existing
instructions settle.

Reassess when observed costs, failures or another proposed revision materially change what can be
established, including the capacity left for final verification. Raise that tradeoff while the
user can still redirect the work. All caps remain binding until changed by authorization: a
possible follow-up does not permit overruns, transfers between pools or resets.

At a limit or stopping point, report which constraint mattered, what was established and what
remains unsupported. Recommend further resources only for a credible investigation or measurement
that could change the decision, explaining the expected learning and uncertainty rather than
promising an improvement. If broken measurement, or a missing approach after generating
proposals, is the bottleneck, explain what must change before more repetitions would help. An inconclusive result or no accepted change
can be the appropriate outcome.

### Host notes

- Measuring another checkout (a worktree for a change, or the pre-change revision for a
  baseline): it gets the same `relai/` (copy it if it is not committed, and link `relai/.env`
  without reading it), and the harness runs that checkout's source.
- When independent review is required, use a reviewer with fresh context, such as a subagent
  without inherited history. Give it the review brief and the paths, never your own conclusions.

## Defaults

Starting points, not rules. Change them here or in an agreement, and record why in `decisions.md`.

| Default | Value |
| --- | --- |
| Questions per sitting | 8 |
| Judge flagged for low agreement | below 90% over 3 or more judge checks |
| Judge checks per new or changed judge | 1 or 2 (a high and a low score) |
| Labelled pull request revisions per repository for judge calibration (`coding-evals`) | about 10, recent, at least 3 accepted and 3 changed; declined ones when the history has them |
| Traces that call for triage instead of reading each in full | about 50 or more |
| Review app threshold: traces to review above which RELAI builds a review app without asking | 5 |
| Triage pilot before a full run | 20 traces |
| Benchmark fidelity pilot | 3 to 5 cases |
| Benchmark split small enough to run whole | under about 50 cases |
| Benchmark held-out sample (`benchmark.py init --held-out-n`) | 80 cases |
| Derived benchmark splits (`--derive-splits`, only when agreed) | 60/20/20 by category; or a fifth of development when only the validation split is missing |
| Board history | last 5 runs per test; last 5 changes |
| Priority suggestion (the `improve` skill's `prioritization.md`) | decay 0.7, exploration 0.3 |
