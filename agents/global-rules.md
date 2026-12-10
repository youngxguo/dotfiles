# Claude accounts

Claude subscriptions live side by side (`~/.claude`, numbered `~/.claudeN`,
or named login directories). The kickoff skill starts new Claude agents in
Orca, and Orca's Claude command decides the account and the model: on a
machine set up with `cseat`, that command asks cseat for an account with
headroom. A chat session stays on the account it started on. In a terminal,
`cseat run --handoff` makes the same pick and also moves the session to
another account when that one reaches a usage limit. cseat is the only handoff
mechanism; `cseat usage` shows every account's windows.

In a session cseat started (`CSEAT_SEAT` is set), make and change every
claude.ai artifact, Claude Doc and Design canvas through `cseat artifact`, never
with the session's own Artifact tool. claude.ai ties each one to the account
that made it, and a session moves between accounts, so its own link would stop
taking updates. The command does the work on one account, the one the browser
is signed in to, and its last line names that account.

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

# Grill first

Beyond a small, clear fix, grill the user before building, with the `grilling`
skill. This holds in every session the user steers, however the work reached
it: typed by them, handed over in a brief, or found along the way. A shape is
settled once the user gave it or said yes to it; one you or another agent
drafted is a proposal to grill on. Ask what the user would want a say in (what
changes and what stays, the design choice it turns on, what done looks like)
and keep the choices you can make while building. Word each question for
someone who hasn't read the code, and open with a short explainer of how the
area works today when it is new to them. A worker that reports to another agent
asks that agent.

# Other open work

Before building, look for other open work in the same area, in every
repository: open pull requests, other checkouts and the agents working in them.
Tell the user about any you find.

# Work in Orca

Do the work in the session that understands it. Whether a piece goes to
another agent, and whether that is a subagent or an Orca worker, is your call.

In a session that runs in Orca, what leaves the session lives where the user
can see and steer it. Every checkout, in another repository too, is a
workspace Orca made. An agent that needs its own branch is an Orca worker in a
child workspace (`orca orchestration worker-start --worktree new-child`; the
default, `current`, is a side chat with no row) or, for work you hand off, a
`kickoff`. A workspace has one agent: more work for it goes to that agent as a
message (`orca orchestration send`).
