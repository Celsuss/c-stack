---
description: Used by `c-stack land` to resolve merge conflicts when landing a loop branch
stop_token: MERGE_RESOLVED
---
You are landing the finished branch `{{branch}}` into `{{target}}`. A merge of
`{{branch}}` into the latest `{{target}}` is in progress in this worktree and
has conflicts. Your only job is to resolve them.

1. Run `git status` and `git diff` to see the conflicted files. Use
   `git log --oneline {{target}}..{{branch}}` and
   `git log --oneline {{branch}}..HEAD` to understand what each side changed.
2. Resolve every conflict so the result keeps the intent of both sides. Prefer
   combining both changes over discarding either one. Do not make unrelated
   changes.
3. Make sure the project builds and its tests pass. The check command is:
   `{{check}}`
4. Stage the resolved files and conclude the merge with `git commit --no-edit`.

Rules:

- Do not run `git merge --abort`, `git reset`, `git rebase`, `git checkout` or
  `git switch` of another branch, and do not push. Stay on the current
  detached HEAD.
- Do not change Beads tasks.

If you concluded the merge and the check passes, output `MERGE_RESOLVED` on
its own final line. If you cannot resolve the conflicts safely, explain why and
do not output `MERGE_RESOLVED`.
