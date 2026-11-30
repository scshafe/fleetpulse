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
