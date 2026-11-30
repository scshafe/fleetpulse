# fleetpulse: the owner's brief

One place to see whether everything the owner runs is doing its job: an iOS
app with a home-screen widget that shows health checks across his projects,
virtual machines, the OpenClaw assistant and anything else that can report.

## Owner decisions (2026-11-29)

- **A custom iOS app with a widget.** The user side is the owner's own app,
  not an existing dashboard or a third-party client.
- **Everything can report.** Each project, VM, the OpenClaw assistant or any
  other part of the fleet can report a health status that the app shows.
- **The backend may use open-source tools** where that makes sense. The app
  talks to it through an interface this project owns.
- **Repository:** public, MIT licence, named fleetpulse.

## What it must get right

These come from the review of the idea with the owner. The design shows how
each one is met.

- **Silence is a failure.** A reporter that stops reporting turns its checks
  stale, and stale is shown as a problem. The part that collects the reports
  is itself watched by something that does not run on the same machine.
- **Never green from old data.** Every status shows how old it is. The widget
  and the app say so when they could not refresh.
- **A widget is not an alarm.** iOS refreshes a widget when it chooses, often
  tens of minutes apart. Whatever must reach the owner at once needs another
  path (a push notification, or the Telegram alarms he has today).
- **Checks mean "it does its job".** A check is a small number of facts per
  reporter that the owner cares about (mail was checked in the last hour, the
  last backup finished, the site answers), not "the process exists".
- **Untrusted reporters get no credentials.** Some reporters are sandboxes
  that must not hold fleet keys. They are asked for their state from outside,
  or they can state only their own checks and nothing else.
- **A reporter cannot speak for another.** What one reporter sends can change
  only its own checks.

## Rules

- **No fleet data in git.** No hostnames, addresses, account names, check
  lists of the real fleet or real statuses go in the repository, its issues
  or its CI logs. The fleet's own configuration lives outside this
  repository. Fixtures use made-up reporters.
- **Never write the tailnet's name.** Use `<tailnet>` (for example
  `fleetpulse.<tailnet>.ts.net`).
- **No secrets in git:** no push keys, tokens or signing material.
- **Owner steps.** Deploying, tailnet nodes, runner registration, the Apple
  developer account, push keys and getting a build onto the phone are the
  owner session's work. Put what you need in the PR and ask.
- **The app is built on `scshafe-ios`** (the Sui tokens and components, iOS 26
  floor), like the owner's other iOS apps.

## Open questions for the design

The designer lists a recommendation for each in the design's "Owner
decisions" section; the owner decides.

1. **Backend:** a small service of our own, or an existing open-source tool
   (for example Gatus, Healthchecks or Uptime Kuma) behind our own interface.
   What each would give and cost.
2. **How a status arrives:** the reporter sends it (a heartbeat), the backend
   asks for it (a probe), or both by reporter kind. How silence is noticed.
3. **Alarms in v1:** push notifications from the backend, or the app is the
   overview and alarms stay on Telegram until a later version.
4. **How the phone reaches the backend:** over the tailnet only, or another
   way. What the app and the widget show when the phone is off the tailnet.
5. **Where the backend runs** and what watches it.
6. **Untrusted reporters:** how a sandbox VM is checked without giving it a
   credential worth stealing.
7. **How a project declares its checks,** and how a project whose agent has
   no network access to the backend takes part.
8. **The data model:** reporter, check, status levels (ok, warning, failing,
   stale), how long a status stays fresh, how much history is kept.
9. **Who may write and who may read:** authentication for reporters and for
   the app.
10. **The widget:** sizes, what each shows, the Lock Screen, and how often it
    can refresh in practice.
11. **Getting the app onto the phone:** signing, TestFlight or a direct
    build, and what CI builds.
12. **The first reporters** and the milestones.

## The designer's job (first PR)

1. Write `docs/design.md`: the reporters, the backend, the interface the app
   uses, the app and its widget, how a failure travels from a reporter to the
   owner's eyes, how each point under "What it must get right" is met,
   deployment, and milestones. List every decision the owner must make in an
   "Owner decisions" section. Don't decide those yourself.
2. Keep `scripts/verify` and `dev check .` passing.
3. Build nothing past the skeleton until the owner accepts the design.
