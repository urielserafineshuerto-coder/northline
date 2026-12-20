# Changing instructions given to a model

Use when a candidate changes a prompt, system message, tool description or other instruction that a
model reads, or when testing why the model makes a decision. The [improve-loop](improve-loop.md)
rules on diagnosis, proposals, bundles and acceptance still apply.

## Learn how the model responds to instructions

Models differ in how they follow instructions: where an instruction is most effective (system
message, task message, or text injected later), how long they keep following it, whether they
follow numbered procedures or copy examples literally, and which formats they expect for tools.
Before the first candidate, unless the project already records it, write a short profile of each
model the agent uses. Read the model's documentation (its model card, the provider's prompting
guide and model page) when web access is available and permitted, and run a few single-call
tests: one request with a short instruction in different positions or forms. Record the profile
in the project's knowledge records (for example `records/improve/notes.md`) so later rounds and
challengers reuse it, and extend it when a change depends on a behavior it does not cover.

## Write instructions that change behavior

- Target a decision point seen in the trajectories, and say what to do there and when. For
  example, "After the reproduction passes, run the existing tests for the changed module" names a
  moment and an action; "be careful" names neither.
- When the harness can enforce or perform a step (run a check, show a result at the right
  moment, block an action), prefer that to asking the model to remember it.
- Prefer a minimal diff, and try removing instructions as well as adding them; shorter prompts
  sometimes work better.
- When the model shows little reasoning before acting, test instructions that have it state the
  general rule or the expected behavior before it acts.
- Settings, instruction wording and selection steps can interact. Measure the combination you
  intend to keep rather than assuming individually helpful changes add up.

## Test prompting choices with single calls

A single-call test sends one model call, built the way the harness would build it, several times
under each instruction variant, to see which decision the model makes next and why. One call costs
far less than a run, so use these tests to check that the model follows an instruction before a
measured comparison ([improve-loop](improve-loop.md#before-a-measured-comparison)), to choose
wording, position and length, and to probe a decision while diagnosing.

- **Context.** Prefer a recorded development trajectory rebuilt at the decision point, with the
  harness's prompts, tool definitions and settings; a context missing any of these tests wording
  only. For a change that acts before that point, such as a new system or task template, swap it
  into the recorded context and note that the history was produced without it. When no recorded
  context fits, construct a short one that poses the decision. A request with no history serves
  for the model profile.
- **Before sending.** Write down the decision you want and the one you are trying to prevent.
  Include the incumbent. When the candidate changes only wording, or its effect looks small, also
  include a meaning-neutral rewording of the incumbent (the same instruction in different words),
  so that a change any rewording would cause is not credited to the candidate's content.
- **Read the responses** yourself, or have a subagent that has not seen the plan label a blinded
  copy (the responses without their variants) against the decisions you wrote down, then compare
  how often each variant produces each decision.
- **Ask why.** In a branch after the response, ask a neutral, contrastive question that names the
  alternative ("why did you do X rather than Y?"), and sample the answer several times. Ask it
  about the incumbent's wrong decision while diagnosing, and about any variant that leaves the
  decision unchanged. A model's explanation of its own choice can be reconstructed after the fact
  and may not name the real cause: treat each answer as a hypothesis, and test it with another
  single-call test that changes the input it names.
- **Vary the input.** Change one thing at a time: add or remove a piece of information, show
  related code or test results, remove a misleading test, or reorder the context. The changes
  that alter the decision show what it depends on. An oracle variant supplies the information a
  correct decision needs, for example where a related defect is, taken only from permitted
  development evidence. If the decision then changes, the gap is information; next ask whether an
  in-scope change could obtain it on the normal path without evaluation answers. If the decision
  does not change, that supports a limit of the model.

A single-call test shows the next decision, not the outcome: a changed decision does not show
that the agent does better, so confirm a benefit with behavioral runs. Build the test helper once
and reuse it across rounds; the plugin's `examples/single_call.py` is a skeleton that sends the
variants and samples, writes a blinded copy for labeling, tallies the labels and asks why about
chosen samples, with the parts specific to a project marked for adaptation. Build contexts only
from development trajectories and evidence. Make the calls through the project's runner or model
wrapper, or another helper that reads credentials itself
([Secrets](../../start/template/README.md#fixed-rules)), so you never read secret values and the
spend is recorded where the agreement expects it. Their coverage under the allowance is settled
with the improvement agreement (the improve skill, *Resources*); when an existing agreement does
not cover them, ask before the first such call.
