# batch-integrate

Optional module. Merges card branches in an ephemeral worktree, derives
conventional PR metadata from the commits, and lints the PR contract.

Status: **manifest and CLI surface only.** `hermes integrate run`,
`pr-metadata` and `pr-check` exit 2 with "not implemented in this build". No
branch is pushed and no PR is opened by this version.

Disclosure for the real implementation: it creates temporary worktrees, merges
branches, pushes branches, and calls the `gh` CLI (which opens pull requests).
