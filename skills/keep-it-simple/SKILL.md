---
name: keep-it-simple
description: "Subtract from a change, design, skill, doc or system until the least that does the job is left. Use on your own work before presenting it or opening a PR, when asked to simplify or make something elegant, when the person calls it hacky, contrived or too much machinery, or before bolting on: a special case for a new requirement, or a third fix where two have failed."
---

# Keep it simple

Subtract. The pass ends with less than it started with: fewer parts, fewer
lines, fewer rules. Fewer lines beat a clever layer. The target is what the
person named, or the diff, PR or design this conversation is about, counting
the fix or special case about to land on it.

## The moves

Each is a way for something to disappear.

- **Ask it from scratch.** Had this requirement been there from the start,
  what would have been built? A part bolted on goes back into the design it
  was bolted to. Work out the whole redesign first, carry it through
  everything that refers to the old shape (types, docs, examples, stated
  reasons), and land it in steps that each stand.
- **Find the judo move.** One change at the cause that makes whole branches,
  helpers, modes or steps disappear beats tidying each of them.
- **Cut before you build.** Removal comes before anything is built or
  polished, so new work sits on the smaller base. Keep what observed use
  needs: a guard, option or case nobody has hit goes; a guard stays when the
  state it handles is one that should exist. An instruction that repeats
  another goes, and a reference with nothing of its own is deleted, not left
  as a stub.
- **Collapse what only forwards.** A wrapper with one caller, an adapter with
  one implementation, a step that hands on what it was given: inline it.
- **One home per decision.** A choice made in several places moves to one, and
  the others read it.
- **Delete the old way in the same change.** Callers this repository owns move
  over, and the compatibility layer goes with them.
- **Structure over instruction.** A rule in prose that a type, a check or a
  default can enforce becomes that, and the prose goes. Rules grown one
  incident at a time become one principle.
- **Test the premise.** When two fixes resting on one assumption have failed
  the same check, the assumption is the suspect. Write it down in a sentence,
  then make an observation that would come out differently were it false;
  look at where the failures fall, not only how large they are. The third fix
  waits for that result. If one part always lands on the losing side, change
  what puts it there instead of adding a step that cleans up after it.

## The pass

1. Read all of the target and what it sits on, until you can say what each
   part is for.
2. Try the moves on every part. Each part ends with a cut or a reason it
   stays.
3. Reply with the verdict first: fine as it is, cut, or reshape. Then each
   cut, with what goes and why nothing is lost, and the deeper change with its
   cost when there is one. A target that is already right gets one line.
4. Apply on the person's word; a small, clear cut in work this session owns
   goes in at once. Behavior stays the same: rerun the checks, put back any
   cut that fails one, and say in a sentence what the pass removed.
