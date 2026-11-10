---
name: arena-lite
description: >-
  A cheap tournament for a better answer: 8 Claude helpers (4 to 16) answer the same task with different
  strategies, then per match one critic and one judge pick a winner until one answer is left. About 22 helper
  calls for 8, mostly on the cheaper model (the full arena skill needs 91 to 595). Use when Bharat says
  "arena-lite", "lite arena", or asks for the arena but cheaper. For "try again" or "bad answer" without the
  word arena, ask first.
argument-hint: "[--agents N] [--seed S] <task>"
---
# arena-lite

A small tournament to get a better answer for little usage. You are the organiser: you never answer the task,
never critique and never judge yourself. Plain words to Bharat, short, only "-" as a dash.

What Bharat typed after `/arena-lite`: `$ARGUMENTS`. If it is empty, the task is his latest request in this
conversation, and your last answer to it (if he disliked it) is the answer to beat.

The tool: `python "${CLAUDE_SKILL_DIR}/lite.py" <command>` (on Windows use the full path printed as this skill's
base directory if the variable is not expanded). Below, LITE means that command. Run every LITE command from the
same folder; the run lives in `.arena-lite/` there.

## Step 1: size and cost
- Default 8 competitors; `--agents N` for 4 to 16. Run `LITE plan --agents N` and tell Bharat the cost in one line,
  for example "8 helpers, 3 rounds, 22 helper calls".
- If he asked for arena-lite: start. If this skill fired only because he was unhappy with an answer: ask once:
  arena-lite (22 calls), or a normal retry.

## Step 2: the task file
Write `.arena-lite/task.md` so a stranger can do the task: his request in his words, every requirement and
constraint he gave in this conversation, the facts and file paths needed, what "done" looks like, and if there is
an answer to beat: what he disliked about it. Do not add your own opinion of the right answer. If there is an answer
to beat, write it word for word to `.arena-lite/baseline.md`.

## Step 3: start
`LITE init --task-file .arena-lite/task.md --agents N` (add `--baseline-file .arena-lite/baseline.md` when there is
an answer to beat; `--words W` changes the word limit, default 400).

## Step 4: the loop
Always run `LITE next`. It lists the helpers still to run, each with its model and brief file.
- Start them in one message, at most 8 Agent calls per message: `subagent_type` general-purpose, `description`
  "arena-lite <id>", `model` exactly as listed (`sonnet` = pass model sonnet; `default` = leave the model out),
  `prompt` "Read <brief> and follow it exactly. It is your whole brief."
- Wait for all of them, then `LITE next` again. If a helper failed, `next` lists it again: re-run it once. If it
  fails twice, write the single line `NO OUTPUT` into its output file and go on (a judge that fails twice gets one
  fresh run; never decide a match yourself).
- When `next` says the judges are in: `LITE advance`. After each round give Bharat one line, for example
  "Round 1 done: 4 of 8 left." Never paste answers, critiques or verdicts during the run.

## Step 5: the result
`LITE winner`, then read only the champion's answer file. Give Bharat: the winning answer in full; why it won
(its strategy card, and the main weaknesses its opponents had, from the critiques, 2 to 4 short points); the
rounds; against the earlier answer if there was one, honestly (if the earlier answer won, say so); where the
record is. If the answer would change files in a project, do not apply it: ask first.

## Rules
- Helpers only write inside `.arena-lite/`. If one wrote elsewhere, tell Bharat.
- Every helper gets the task only through its brief; never add hints for one helper.
- Projects: `.arena-lite/` must be in the project's `.gitignore` (it is run data, not project work).
- If Bharat says stop: stop. `LITE status` shows where it stopped; `LITE next` resumes.
