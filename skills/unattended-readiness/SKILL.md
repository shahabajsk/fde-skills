---
name: unattended-readiness
description: Check whether the agent loops in a repository (CI jobs calling Claude Code, Codex or Gemini CLI, shell loops, Python model loops, Stop hooks) are safe to leave running without a person watching, and fix what is missing. Covers six controls: stop condition, budget, independent verifier, human escalation, limited blast radius and saved state. Use before scheduling any agent to run unattended.
---

# Unattended readiness

An agent you schedule overnight needs six things a supervised one can borrow from the person at the keyboard: a stop condition, a budget, an independent verifier, a human escalation path, a limited blast radius, and state that survives between runs. This skill finds every loop, checks all six and fixes what is missing.

## What you produce

One table per loop: control, status (present, missing), evidence (file and line), fix. Then the fixes themselves, as a change the owner can review.

## Step 1. Find the loops

Search for every place an agent starts without a person typing:

```
grep -rnE "claude (-p|--print)|codex exec|gemini (-p|--prompt)|claude-code-action|anthropic|openai" .github scripts src --include="*.yml" --include="*.yaml" --include="*.sh" --include="*.py" --include="*.ts"
grep -rnE "\"(Stop|SubagentStop)\"" .claude
crontab -l
```

Adjust the folders to the repository. List each loop with its trigger, who can fire it, and which credentials it holds. A loop you do not list is one nobody has checked.

## Step 2. Check the six controls

Work in this order. A missing limit on blast radius does the most damage soonest.

| Control | Present when | Not enough |
|---|---|---|
| Blast radius | The job's token has only the permissions it uses, tools are on an allowlist, and text from issues, comments or web pages cannot reach a shell command or a privileged prompt | A prompt that says "be careful"; a permission bypass flag on a machine with real credentials |
| Stop condition | A turn or iteration limit and a job timeout, both set in configuration | "Stop when done", judged by the agent |
| Budget | A spend or token cap per run, and an alert on the daily total | Checking the invoice at month end |
| Independent verifier | Something other than the agent decides success: tests, a schema check, a second system's record | The agent reporting that it succeeded |
| Escalation | A failed or stuck run reaches a named person, and the message says what was tried | A red mark in a dashboard nobody opens |
| State | Progress is saved outside the session, and a rerun does not repeat an action already taken | Restarting from the beginning |

## Step 3. Fix and prove it

1. Fix in the order above, one control per commit.
2. Trigger each one on purpose: set the turn limit to 1, make the verifier fail, run the job twice. Record what happened. A control you have not seen fire is a guess.
3. For agents that run commands on real systems, add the guard hook from [paranoid-sre](https://github.com/shahabajsk/paranoid-sre), so destructive commands need explicit confirmation. Nobody is there to confirm in an unattended run, so check what your agent does with an unanswered question.

## Stop conditions

Do not schedule a loop that is missing blast radius, stop condition or budget. The other three can follow with an owner and a date.

## What a pass does not mean

The controls exist and fired once in a test. They do not say the agent's work is any good: use `eval-harness` for outcomes, and `rollout-runbook` before widening its permissions.
