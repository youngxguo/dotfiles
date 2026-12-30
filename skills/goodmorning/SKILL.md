---
name: goodmorning
description: "Open every Orca workspace again after /goodnight: each area picks its parked work back up. Trigger: 'goodmorning', 'pick everything back up'."
---

# Good morning

The person is back, the next morning or an hour later. `/goodnight` left every
piece of work landed, parked or waiting on them. Open the shop from this one
chat, so they don't type "keep going" in every coordinator's.

1. **Tell every coordinator at once**, with
   `orca orchestration send --to orca_session_id:<id>`, and open your own area
   meanwhile. `orca worktree ps` lists them all. Each knows only what you
   write, so give it the person's own words and these:

   - The night is over, and a close still running stops where it is.
   - Reviews, QA, merges and deploys moved while the shop was shut, so read
     where each parked piece stands now. Then start a worker on it, which goes
     on from its last comment, and folds that comment as outdated once it has:
     left open, it tells everyone who reads the PR later that the work is half
     done.
   - A PR that `/goodnight` opened as a draft is marked ready once its work is
     done. One the person asked for as a draft, or put on hold, stays one.
   - Its questions for the person are asked in its own chat again.

2. **See that each area is really back.** `orca worktree ps` shows who's
   working. You're done when every area with parked work has picked it up, or
   you know why it can't.
3. **Tell the person in a few lines**: which areas are back, what broke
   overnight, and what your own area needs from them.
