---
name: goodnight
description: "Close the night across every Orca workspace: work ends landed, parked or waiting on the person, and the coordinators stay. Trigger: 'goodnight', 'close for the night'. One session's work: /wrap-up."
---

# Goodnight

The person is going to bed. Close the shop; don't finish the work. They should
be able to shut the laptop with nothing half-done running on it, no work that
exists only there, and one short note read. Their coordinators, the top-level
workspaces that each own an area, stay as they are for the morning.

Every piece of work ends in one of three states:

- **Landed.** What the person already said yes to, and is minutes from through
  its gates, merges now. Who may merge doesn't change at night.
- **Parked.** Everything else is pushed, on a PR (a draft if there isn't one)
  whose last comment says what's done and what comes next, well enough for a
  new worker to pick up. Its worker closes and its workspace is removed.
- **Waiting on the person.** A question, a merge or something to look at, with
  your pick.

Reviews and QA already running in the cloud may finish, and scheduled jobs stay
on their schedule.

1. **Send every coordinator the close at once**, with
   `orca orchestration send --to orca_session_id:<id>`, and close your own
   area meanwhile. `orca worktree ps` lists them all; a workspace under no
   coordinator is yours to close. Each knows only what you write, so give it
   the three states, the person's own words, a deadline 30 minutes out, and
   that it should start nothing new, put its questions in its reply to you
   and not in its own chat, and answer the person first if they type there.
   The laptop may be shut within minutes, and everything on it stops then. So
   each area first pushes all it has, unfinished work included, and closes
   after that.
   It replies with three lists: landed, parked and waiting on the person,
   where it says which asks the person has already seen in its chat.
2. **At the deadline, park what's left.** You're done when the only
   workspaces left are the coordinators and the ones you can name a reason for,
   and every checkout left has a clean `git status` and its HEAD on the remote.
   Check that yourself: a reply is a claim.
3. **Leave one note**: what landed, what's parked and its next step, then what
   waits on the person, each ask standing alone. Leave out what can wait
   unnoticed. Reviews, QA and deploys move while the replies come in, so read
   each PR's latest state just before you write, and take off each question
   that was answered elsewhere. A fix for something a deploy is putting live
   goes first. Several decisions go on a page of buttons where the repository
   has one. One answer is enough, here or in the coordinator's chat: you run
   the merges they type here, and pass each other answer to its coordinator in
   their words.

Nothing starts by itself in the morning. `/goodmorning` opens every area again.
