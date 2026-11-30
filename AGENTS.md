# fleetpulse agent notes

- Health checks for the owner's fleet at a glance: an iOS app with a
  home-screen widget (`ios/`) and the backend that collects what projects,
  VMs and other reporters say about themselves (`server/`). `docs/brief.md`
  is fixed; `docs/design.md` is the designer's (the first PR), kept in step
  with the code. Build nothing past the skeleton until the owner accepts the
  design.
- Silence is a failure and old data is never shown as healthy
  (`docs/brief.md`, "What it must get right").
- No fleet data in the repository, its issues or its CI logs: no hostnames,
  addresses, account names, real check lists or real statuses. Fixtures use
  made-up reporters. Never write the tailnet's name: use `<tailnet>`.
- No push keys, tokens or signing material in git.
- Deploying, tailnet nodes, runner registration, the Apple developer account,
  push keys and getting a build onto the phone are the owner session's work:
  put what you need in the PR and ask.
- Public, MIT. CI runs on GitHub: wait for it before merging.

<!-- scshafe-dev:begin landing -->
## Verify and landing

Managed by scshafe-dev: `dev adopt` and `dev update` refresh this section from `dev.toml`; change `dev.toml`, not these lines.

Before finishing, both of these must pass:

```sh
./scripts/verify
dev check .
```

How a change lands:

1. Work on a branch and open a PR.
2. Run the two commands above. If the repository is private, GitHub Actions does not run for it: verify locally and say in the PR what you ran. If it is public, wait for CI to be green.
3. Merge your own PR with a merge commit, one change at a time: `gh pr merge <N> --merge --subject "Merge #<N>: <title>"`. Never squash or rebase (both are off on the repository), and pass `--subject`: `gh pr merge` does not make the `Merge #N: <title>` subject by itself.

The project's agent may merge its own PR and push `main`; there is no approval gate.
<!-- scshafe-dev:end landing -->
