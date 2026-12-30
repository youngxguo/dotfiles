---
name: goodnight
description: "Close the night across every Orca bot and workspace: work ends landed, parked or waiting on the person. Trigger: 'goodnight', 'close for the night'. One session's work: /wrap-up."
---

# Goodnight

The person is going to bed. Close the shop; don't finish the work. They should
be able to shut the laptop with nothing half-done running on it, no work that
exists only there, and one short note read.

Every piece of work ends in one of three states:

- **Landed.** What the person already said yes to, and is minutes from through
  its gates, merges now. Who may merge doesn't change at night.
- **Parked.** Everything else is pushed, on a PR (a draft if there isn't one)
  whose last comment says what's done and what comes next, well enough for a
  new worker to pick up. Its worker closes and its workspace is removed.
- **Waiting on the person.** A question, a merge or something to look at, with
  your pick. A bot puts each on its own item, as Needs you.

Reviews and QA already running in the cloud may finish, and scheduled jobs stay
on their schedule.

1. **Send every bot in `orca bot list` the close at once**, with
   `orca orchestration send --to bot:<name> --type handoff`. Meanwhile close
   your own work, and every workspace in `orca worktree ps` under no bot. A bot
   knows only what you write, so give it the person's own words, a deadline 30
   minutes out, the three states and the morning below. Tell it to push all it
   has first, unfinished work included, because the laptop may be shut within
   minutes; to answer the person first if they type in its chat; and to reply
   with its work in each state.
2. **At the deadline, park what's left.** You're done when the only
   workspaces left are the bots' own and the ones you can name a reason for,
   and every checkout left has a clean `git status` and its HEAD on the remote.
   Check that yourself: a reply is a claim.
3. **Leave one note**: what landed, what's parked and its next step, then what
   waits on the person, each ask standing alone. Name the parked work no bot
   will pick up. Leave out what can wait unnoticed. Just before you write, read
   each PR's latest state and take off each question answered elsewhere. A fix
   for something a deploy is putting live goes first. One answer is enough,
   here or on the bot's item: you run the merges they type here, and pass every
   answer to its bot in their words.

**The morning.** A bot starts nothing new until its first scheduled review of
the morning, or until the person says the night is over. One with no repeating
schedule sets itself a wake now: `orca automations create --bot <name> --once
--by <time>`. Then it reads where each parked piece stands, and starts a worker
that goes on from the last comment and folds it as outdated, so the PR stops
reading as half done. A finished draft is marked ready only if goodnight opened
it.
