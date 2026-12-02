---
name: wrap-up
description: "Finish this session's work and remove its worktree: merge what is ready, settle what is open, then tear down. Use for 'wrap up', 'teardown' or 'td', alone or after 'merge' or 'close'."
---

# Wrap up

The person is done here. A wrap up ends with nothing open, nothing lost and
the worktree gone. A repository's own merge, close or teardown skill does its
step; this skill sets the order and covers a repository that has none.

1. **Take stock.** List what this session leaves open: its PRs and their
   state, uncommitted or unpushed work, anything the person said yes to that
   is not finished, questions still unanswered, workers or worktrees it
   started, anything it left running, and whatever else this message asks for
   ("kickoff 2 and 3 and teardown"). Every later step works from this list.
2. **Settle what needs no answer.**
   - An open PR merges once its gates pass: required checks green and the
     review the repository asks for. Wrapping up is the go-ahead to merge.
     Wait for the gates and fix what is yours to fix.
   - A PR the person asked to close closes with the reason in one sentence,
     and one they asked to keep open stays open.
   - Commits get pushed, other asks in the message get done, workers get
     collected or stopped, and what is running gets stopped.
3. **Ask the rest in one round,** each question with your recommended answer.
   Unfinished work the person said yes to: finish, ticket or drop. Uncommitted
   files: keep or drop. With nothing left on the list, ask nothing.
4. **Tear down** once every item is merged, closed, handed on or dropped on
   the person's word. Remove the linked worktree and its local branch; the
   main checkout and the remote branch stay. Under Orca,
   `orca worktree rm --worktree "path:<root>"`; elsewhere
   `git worktree remove`. Removal ends this session, so it is the last call,
   scheduled a few seconds out, after the report.

The report is two lines: what merged, closed or was handed on, and what was
removed. While an item waits on a gate or an answer, the worktree stays and
the report names what it waits on.
