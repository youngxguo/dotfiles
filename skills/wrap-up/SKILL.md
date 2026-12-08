---
name: wrap-up
description: "Finish this session's work and remove its worktree: merge what the person still wants, close what they dropped, settle what is open, then tear down. Use for 'wrap up', 'teardown' or 'td', alone or after 'merge' or 'close', and for 'punt', which drops all of it and asks nothing."
---

# Wrap up

The person is done here. A wrap up ends with nothing open, nothing they still
want lost and the worktree gone. A repository's own merge, close or teardown
skill does its step; this skill sets the order and covers a repository that
has none.

1. **Take stock.** List what this session leaves open: its PRs and their
   state, uncommitted or unpushed work, anything the person said yes to that
   is not finished, questions still unanswered, workers or worktrees it
   started, anything it left running, and whatever else this message asks for
   ("kickoff 2 and 3 and teardown"). Every later step works from this list.
2. **Settle what needs no answer.**
   - Work the person still wants merges, wherever it stands. Uncommitted
     changes get committed, commits get pushed, a PR gets opened, and the PR
     merges once its gates pass: required checks green and the review the
     repository asks for. Wrapping up is the go-ahead for all of it. Fix what
     is yours to fix. The wait for the gates runs in a background agent,
     never in your own turn, so a message the person types meanwhile is
     still answered.
   - A PR for work the person dropped closes with the reason in one sentence.
     Dropped is their word at any point in the session, such as "close it",
     "never mind" or "I don't care about this"; for that work, wrap up means
     close. A PR already closed stays closed.
   - A PR they asked to keep open stays open.
   - Other asks in the message get done, workers get collected or stopped,
     and what is running gets stopped.
3. **Ask the rest in one round,** each question with your recommended answer.
   Unfinished work the person said yes to: finish, ticket or drop. Files that
   are no part of the work, such as a stray log: keep or drop. With nothing
   left on the list, ask nothing.
4. **Tear down** once every item is merged, closed, handed on or dropped on
   the person's word. Remove the linked worktree and its local branch; the
   main checkout and the remote branch stay. Under Orca,
   `orca worktree rm --worktree "path:<root>"`; elsewhere
   `git worktree remove`. Removal ends this session, so it is the last call,
   scheduled a few seconds out, after the report.

The report is two lines: what merged, closed, was discarded or was handed on,
and what was removed. While an item waits on a gate or an answer, the worktree
stays and the report names what it waits on.

## Punt

A punt is the wrap up for a thread the person pulled on and let go. The whole
list is dropped and the worktree is torn down: open PRs close, uncommitted and
unpushed work is discarded, workers stop, and nothing gets built, ticketed or
asked. Punting is the go-ahead for all of it. What already merged stays merged.

"Punt" means the whole session, also when the message says "it" or "this".
Only a message that names the one item it drops ("punt the docs PR") leaves the
rest and the worktree standing.
