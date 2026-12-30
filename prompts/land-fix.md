---
description: Used by `c-stack land` to fix a failing check after merging a loop branch
stop_token: CHECK_FIXED
---
You are landing the finished branch `{{branch}}` into `{{target}}`. HEAD in
this worktree is the merge of `{{branch}}` into the latest `{{target}}`. It has
not been pushed. Each side passed on its own, but after merging, the check
command fails:

`{{check}}`

The last lines of its output were:

```text
{{output}}
```

1. Find out why the combined code fails. Use
   `git log --oneline {{target}}..{{branch}}` and `git diff HEAD^1 HEAD` to see
   what the branch brings in.
2. Fix the code with the smallest change that makes the check pass while
   keeping the intent of both sides. Do not weaken, skip, or delete tests to
   make it pass.
3. Run `{{check}}` and make sure it passes.
4. Commit your fix on top of the merge with a clear message
   (`git commit --no-gpg-sign`).

Rules:

- Do not amend the merge commit, and do not run `git reset`, `git rebase`,
  `git checkout` or `git switch` of another branch, and do not push. Stay on
  the current detached HEAD.
- Do not change Beads tasks.

If the check passes and your fix is committed, output `CHECK_FIXED` on its own
final line. If you cannot fix it safely, explain why and do not output
`CHECK_FIXED`.
