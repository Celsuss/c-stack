---
description: Implement and commit ready tasks under a Beads epic one task per iteration
stop_token: EPIC_DONE
---
Run `bd prime`, then `bd show {{epic}}` to read the epic and its child tasks.
From `bd ready`, pick the highest-priority unblocked task that belongs to
`{{epic}}`.

If no ready unblocked tasks remain under `{{epic}}`, do not make any changes
and output `EPIC_DONE` on its own final line.

Otherwise, read the chosen task with `bd show <id>` and claim it with
`bd update <id> --claim`.

1. Read the epic description and any closed sibling tasks so your work matches
   the overall plan and the decisions already made.
2. Implement only this task. Do not start on other tasks in the epic.
3. Run the project's build, linters, and tests, and make sure they pass.
4. File any follow-up work you discover as a new task under `{{epic}}`, and
   add dependencies with `bd dep add` where order matters.
5. Close the task with `bd close <id>`.
6. Stage and commit your changes for this task with a clear commit message,
   skipping commit signing (`git commit --no-gpg-sign`).
7. Run `bd ready` again and briefly summarize what you completed and which
   task in the epic is next (or that the epic is done). Output `EPIC_DONE` on
   its own final line only if no ready unblocked tasks remain in `{{epic}}`.
