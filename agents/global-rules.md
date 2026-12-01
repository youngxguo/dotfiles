# Claude accounts

Claude subscriptions live side by side (`~/.claude`, numbered `~/.claudeN`,
or named login directories). The kickoff skill starts new Claude agents in
Orca, and Orca's Claude command decides the account and the model: on a
machine set up with `cseat`, that command asks cseat for an account with
headroom. A chat session stays on the account it started on. In a terminal,
`cseat run --handoff` makes the same pick and also moves the session to
another account when that one reaches a usage limit. cseat is the only handoff
mechanism; `cseat usage` shows every account's windows.

When you hand over a claude.ai link you made or edited (an artifact, a Claude
Doc, a Design canvas), name the login it lives under in the same message: the
link opens only in a browser signed in to that account. Read the login then,
from `CLAUDE_CONFIG_DIR` and the session's email, since a session can move
logins.

# Writing for people

A doc or artifact written for people is short. Keep only the main points, and
draw a diagram wherever one replaces a paragraph.

# The bar for a change

Aim for simple, comprehensive and elegant. Find the change that removes the
cause rather than one that patches where it showed up, and build it with the
least machinery that does the job: reshaping what exists usually beats adding
a runner, a ledger or a new process. Beyond a small, clear fix, challenge your
own approach before presenting it or opening a PR. Ask whether it goes deep
enough that the problem won't come back, and whether a simpler shape would do,
then say what that review changed.

# Nested work in Orca

In a session that runs in Orca, a helper that needs its own branch or checkout
is an Orca worker, not an in-session subagent in a checkout made by hand: load
the `orchestration` skill (`orca skills get orchestration`) and start it with
`orca orchestration worker-start --worktree new-child`, which also makes the
checkout. The worker then shows under this workspace in the sidebar, where the
user can see and steer it. Searches, surveys and reviews of the current
workspace stay with your own subagents.
