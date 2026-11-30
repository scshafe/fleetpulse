# fleetpulse: design

Status: **proposed**, 2026-11-29, for the owner to accept. Nothing past the
skeleton is built until then. The brief ([brief.md](brief.md)) is fixed; this
document is the designer's and is kept in step with the code.

Every decision the owner must make is in [Owner decisions](#owner-decisions)
(D1 to D12, one per open question in the brief). Everywhere else this document
describes the design **as recommended**; where a recommendation is not
accepted, the sections it touches change. Section headings say which decision
a part depends on.

Nothing here names a real host, address, account, check or status. Examples
use made-up reporters (`demo-mailer`, `demo-sandbox`). The tailnet is written
`<tailnet>`.

## 1. What it is

A small backend collects what the owner's reporters say about themselves (or
what it finds out about them from outside). An iOS app and a home-screen
widget show the result. The product is one sentence: **at a glance, is
everything doing its job, and how old is what I am looking at.**

Not in scope: being an alarm (see section 11), graphs, metrics storage,
logs, anything that acts on a reporter (restart, fix).

## 2. Terms

- **Reporter**: one thing that can be healthy or not: a project, a VM, the
  OpenClaw assistant, a backup job. Has an id and a name.
- **Check**: one fact the owner cares about, belonging to exactly one reporter
  ("mail was checked in the last hour", "the last backup finished", "the
  site answers"). A reporter has a small number of them (target: 1 to 6).
- **Level**: `ok`, `warning`, `failing` or `stale`. The first three are what a
  reporter or probe says; `stale` is what the backend concludes when nothing
  has been heard in time.
- **Fresh for**: how long after a report its level may still be believed. Per
  check.
- **Heartbeat reporter**: sends its own reports. **Probe reporter**: is
  asked from outside; it sends nothing and holds nothing (section 5).

## 3. How the brief's points are met

| The brief says | The design |
| --- | --- |
| Silence is a failure | Every check has `fresh_for`. The backend computes the level a check *has now* from the time of its last report: past `fresh_until`, it is `stale`, whatever it last said. Nothing is `ok` by default: a check that has never reported is `stale` ("never reported"), so a forgotten or broken reporter is visible from the day it is declared (sections 6, 7). |
| The collector is itself watched from elsewhere | The backend reports its own checks like any reporter and sends a heartbeat every minute to a dead-man's switch that runs on another machine, outside the fleet's network; that switch alerts when the heartbeat stops (D5, section 13). The app and the widget are the second watcher: they say so when the backend does not answer. |
| Never green from old data | Every row shows its age. The server computes levels; the app and the widget recompute them from `fresh_until` on the phone, so a snapshot ages correctly offline. A snapshot older than the refresh limit makes the whole display "unconfirmed": ok is drawn muted with its age, never as plain green (sections 9, 10). |
| A widget is not an alarm | v1 does not pretend it is. Alarms stay on Telegram; an optional notifier sends transitions there (D3). WidgetKit's real limits are in section 10. |
| Checks mean "it does its job" | The registry holds named facts with a description and a `fresh_for` that is the job's own period, not "process exists". Liveness-only checks are discouraged in the declaring guide (section 8.3). |
| Untrusted reporters get no credentials | Probe reporters hold nothing: the backend (or a prober) checks them from outside and decides the level itself from fixed fields it parses (D6, section 5.2). |
| A reporter cannot speak for another | A reporter's token is bound to its reporter id (or, for a prober, to an explicit list). The server derives the reporter from the token, never from the body, and refuses any check that is not that reporter's (section 12). |

## 4. Architecture (as recommended)

```
 heartbeat reporters ──PUT report (bearer token)──┐
 (projects, jobs, VMs that may hold a token)      │
                                                  ▼
                                    ┌───────────────────────────┐
 probe targets  ◄──── asked ────────│  fleetpulse server        │──► dead-man's switch
 (sandbox VM, sites)    from outside│  ingest · freshness ·     │    (another machine,
                                    │  prober · SQLite          │     outside the fleet)
                                    └─────────────┬─────────────┘
                                                  │ GET /v1/overview (read-only token)
                                                  │ over the tailnet
                                       ┌──────────┴──────────┐
                                       ▼                     ▼
                                   iOS app              widget (own fetch)
                                       └── shared snapshot (app group) ──┘
 optional: server ──transition──► Telegram (D3)
```

Four parts, each with one job:

1. **Ingest**: accepts reports, checks who may say what, stores the latest
   state of each check.
2. **Freshness engine**: turns "last report and `fresh_for`" into a level now.
   It is a pure function of the stored state and the clock, so it is tested
   with a fake clock.
3. **Prober**: runs the probe reporters' checks from outside and feeds the
   results to ingest through the same code path as a report.
4. **Read API**: one small snapshot document the app and widget fetch.

The server is a single process and a single SQLite file. It is small by
choice: the fleet is one owner's, a few dozen checks at most.

## 5. Reporters

### 5.1 Heartbeat reporters (the reporter sends)

A project, job or VM that may hold a write token sends its checks on its own
schedule, at least as often as the shortest `fresh_for` among them divided by
three (so two reports can be lost before the check goes stale). It reports:
level, one short message, and optionally what time it observed the fact. The
backend trusts the clock of the *backend* only (`received_at`); a reporter's
clock never decides freshness.

Examples of what that looks like in practice: a mail checker that reports
"mail was checked in the last hour" every ten minutes; a backup job that
reports after each run; a service that exposes its own health and has a
sidecar that forwards it. A report is one HTTP request with a small JSON body
(section 8.1). A reporter can be a shell one-liner, so no SDK is needed.

### 5.2 Probe reporters (the backend asks) and untrusted reporters (D2, D6)

A probe reporter sends nothing. The backend asks. This is the only way a
sandbox that **must hold no fleet key** can take part, and it is the better
way to check a site or a VM for another reason: a dead reporter cannot report
that it is dead, but it cannot be silent to a probe either.

Probe kinds in v1, each declared in the server's configuration with its own
schedule, timeout and rule:

- `http`: GET a URL; the rule maps the status code and, optionally, a small
  JSON body to a level. The body is parsed against a fixed schema, capped at
  4 KB; anything else is a `failing` result with a fixed message.
- `tcp`: connect to a port.
- `command`: run a fixed, read-only command on the target over SSH with a key
  that the target restricts to that one command (a forced command). The
  target holds only the prober's *public* key. Nothing on the target can
  reach the fleet, and the output is data, never code (below).

Rules for what a probe accepts from an untrusted target:

- The **level is decided by the prober's rule**, from parsed fields
  (booleans, numbers, enumerations), not taken from text the target wrote.
- The **message** is chosen from a fixed set of strings per check
  (`"ok"`, `"no answer"`, `"unexpected value"`), plus at most one number. The
  target never controls what the owner reads.
- Size, time and rate are capped. A target that returns garbage, hangs or
  floods is a `failing` check, not a problem for the server.
- A probe that cannot run at all (the prober is down, the network is cut) does
  not produce `ok`: no result arrives, the check goes `stale`. So the prober's
  own silence is caught by the same rule as everyone's.

What a probe can see from outside is limited to what is observable from
outside: reachability, an answering health endpoint, a timestamp or counter
the target exposes read-only, the age of an effect the target has on the
world. The design does **not** pretend a sandbox's internal state can be
vouched for by the sandbox. For the owner's assistant sandbox, check design is
an owner-session task in M5 (section 15) because it depends on what the
sandbox exposes; the design only fixes the mechanism.

### 5.3 The backend as a reporter

The server has a reporter of its own, `fleetpulse`, with checks such as "the
database accepts writes", "the prober's last cycle finished within its
interval" and "the dead-man's switch accepted the last heartbeat". It uses the
same freshness engine, so a stalled prober is a stale check, not a quiet
omission.

### 5.4 Projects whose agent cannot reach the backend (D7)

The project agents run without access to the tailnet, by design, so they
cannot report. This is mostly not a gap, because what is monitored is the
*deployed thing*, not the agent: the deployed service reports (or is probed),
and the agent is not asked to. Where a project has a real fact to publish,
the project files a request (`request file fleetpulse ...`) naming the check
in words, and the owner session adds it to the fleet configuration (D7). No
agent is given a write token to the fleet's backend.

## 6. Data model (D8)

All times are UTC, server clock. Durations are seconds.

```
Reporter   id (slug)  name  kind (heartbeat | probe)  group  enabled
Check      id (slug, unique within reporter)  reporter_id  name  description
           fresh_for  [rank]
State      check_id  level_reported  message  received_at  observed_at?
           level_since  (when the *effective* level last changed)
Transition check_id  at  from_level  to_level  message   (history)
Token      reporter_or_prober_id  hash  created_at  revoked_at?   (section 12)
```

**Effective level** (what everyone shows), computed at read time:

```
fresh_until = received_at + fresh_for
effective   = stale   if never reported or now > fresh_until
              level_reported otherwise
```

`stale` carries a reason: `never reported`, `silent for <age>`. A check
that reports `ok` and then falls silent is `stale` the moment `fresh_until`
passes, and it is `stale`, not `failing`, because the backend does not know
the reporter failed: it knows it cannot say it is fine.

**Roll-ups.** A reporter's level is its worst check; the fleet's level is its
worst reporter. Severity order, worst first: `failing`, `stale`, `warning`,
`ok`. Stale ranks above warning because silence is a failure (the brief); if
the owner prefers it below, only the order changes. A disabled reporter is
excluded and listed as disabled, never counted as ok.

**Defaults** (all per check, overridable in the declaration): `fresh_for` is
`3 × the reporter's report interval`; a probe's is `3 × its schedule`. Why
three: one lost report must not flip a check, two in a row should.

**History.** The server keeps every *transition* of a check's effective level
(who, when, from, to, message) for 90 days, plus the latest state. Raw reports
are not kept beyond the latest one per check. From transitions it can answer
"how long has this been failing" and a 30-day up-ratio per check, which is all
the app shows. Alternatives and costs are in D8.

**Size.** A few dozen checks give a snapshot well under 50 KB and a database
of a few hundred KB after a year of transitions; no tuning is needed.

## 7. Backend internals (D1, D5)

- **Language and shape (as recommended):** Python 3.12, Starlette and uvicorn,
  SQLite in WAL mode, built with uv. This is the shape of the owner's Parley
  relay, so the Dockerfile, the deploy lane, the consistent SQLite backup copy
  and the test approach already exist as a model. One image, one process,
  runs as a non-root user.
- **Ticker:** every 15 seconds the server re-evaluates every check and
  records a transition when an effective level changes (including to `stale`).
  This is for history and the notifier; the API never waits for it, because it
  computes the level from the clock on each request.
- **Prober:** an asyncio loop inside the same process, one task per probe with
  a timeout. Splitting it into a second process on another host is possible
  because it talks to ingest through the same interface (a prober holds a
  token scoped to the reporters it is assigned).
- **Configuration** lives outside git: a TOML file (reporters, checks, probe
  rules, `fresh_for`) and a directory of secret files (token hashes, the
  notifier's bot credential if D3 asks for one, the dead-man's switch URL),
  mounted into the container. The repository holds only a schema, a fully
  made-up example file, and the code that validates both. Real files are the
  owner's; the server refuses to start on a config it cannot validate.
- **Clock:** the server compares its clock with the phone's through the
  `server_time` field in every snapshot and the app warns when they differ by
  more than a minute (a wrong server clock would silently age everything).
- **Failure of the server's own pieces** always surfaces as a check of the
  `fleetpulse` reporter (5.3), never as a log line only.

## 8. The interface the app uses

The app and the widget talk only to this interface, so the backend behind it
can change without an app release (D1). JSON over HTTPS, `v1` in the path,
additive changes only within `v1`.

### 8.1 Write (heartbeat reporters and the prober)

```
PUT /v1/report
Authorization: Bearer <reporter token>

{
  "checks": [
    {"id": "mail-checked", "level": "ok",      "message": "checked 4 min ago"},
    {"id": "backup-done",  "level": "warning", "message": "last run took 3x longer"}
  ]
}
```

- The reporter is the token's reporter. There is no reporter id in the body to
  trust. A prober's token also names the reporters it may speak for, and the
  body then carries `"reporter": "<id>"` which must be in that list.
- `level` is `ok`, `warning` or `failing`. `stale` cannot be reported.
- `message` is at most 200 characters, plain text, shown as text only.
- Any check id that is not declared for that reporter makes the whole request
  `422` with the ids named, and counts toward the `fleetpulse` reporter's
  "unexpected reports" check (so a typo does not look like silence in the
  wrong place, and it is noticed). A partial write never happens.
- Idempotent: the same body twice is harmless; reports carry no sequence.
- Limits: 64 KB body, and a rate limit per token that makes a flooding
  reporter cost only itself.

### 8.2 Read (the app, the widget, and nothing else)

```
GET /v1/overview
Authorization: Bearer <read-only token>
```

```json
{
  "server_time": "2026-11-29T14:05:12Z",
  "level": "failing",
  "reporters": [
    {
      "id": "demo-mailer", "name": "Demo mailer", "group": "demo",
      "level": "failing", "enabled": true,
      "checks": [
        {"id": "mail-checked", "name": "Mail checked in the last hour",
         "level": "failing", "level_reported": "failing",
         "message": "last check 2 h ago", "received_at": "2026-11-29T14:04:50Z",
         "fresh_until": "2026-11-29T14:34:50Z", "since": "2026-11-29T12:02:00Z"},
        {"id": "backup-done", "name": "Last backup finished",
         "level": "stale", "level_reported": "ok",
         "message": "silent for 51 min", "received_at": "2026-11-29T13:14:00Z",
         "fresh_until": "2026-11-29T13:44:00Z", "since": "2026-11-29T13:44:00Z"}
      ]
    }
  ]
}
```

- One request returns everything (the fleet is small), so the widget needs a
  single fetch within its time limit.
- `level` is the effective level computed on the server;
  `level_reported` and `fresh_until` let the phone recompute it as time
  passes. `server_time` is the clock the ages are relative to.
- `GET /v1/checks/{reporter}/{check}/history` returns the transitions (90 days
  by default) and the 30-day up-ratio, for the detail screen only.
- `GET /healthz` is unauthenticated, tells only whether the process answers
  and the database is writable, and is for the deploy witness and the
  watchers. It reveals nothing about the fleet.

### 8.3 The guide for declaring a check

A check is declared in the fleet configuration with a one-sentence
description of **the job it vouches for** and a `fresh_for` that is that job's
own period (a backup that runs daily has a `fresh_for` of 26 hours, not five
minutes). If the only available fact is "the process is running", the
declaration must say so in its description: liveness is allowed but is not
what the owner means by "it does its job", so the guide asks for the job fact
first. A check that cannot be made fresh, because the fact is rarely
produced, should be reported by the system that notices its absence, not by
the thing that failed.

## 9. The app

SwiftUI, iOS 26 floor, built on `scshafe-ios` (`ScshafeTokens` and
`ScshafeComponents`: `SuiChip`, `SuiBanner`, `SuiEmptyState`, `SuiLoadable`,
`SuiToast`, glass). No third-party UI dependency.

**Screens**

- **Overview.** A fleet banner at the top (the worst level and a count:
  "2 failing, 1 stale") and, below it, reporters grouped by `group`, worst
  first, then by name. Each reporter row has its level chip, its name, its
  worst check's message and the age of its *oldest* relevant report. Pull to
  refresh; refreshes on foreground and then every 30 s while visible.
- **Reporter detail.** Its checks with level, message, the age and "since";
  tap a check for the transition list and the 30-day up-ratio.
- **Settings.** Backend address, the read token (Keychain, shared with the
  widget through a keychain access group), the time of the last successful
  refresh, and the clock-skew warning.
- **Not reachable.** When a refresh fails the app keeps showing the last
  snapshot, dimmed, under a `SuiBanner` ("Cannot reach fleetpulse. Showing
  data from 25 min ago."), and every level is recomputed from `fresh_until`.
  It never clears the screen (that hides information) and never leaves levels
  as if current.

**Levels as tones.** `ok`, `warning` and `failing` map to Sui's `ok`, `warn`
and `danger` tones. Sui has no stale tone. Stale needs to be loud (it is a
problem) and distinguishable from failing (we do not know vs we know it is
bad). Proposed: tone `danger`'s palette with a distinct symbol
(`clock.badge.exclamationmark`) and the word "Stale"; colour is never the
only signal (Sui already guarantees a symbol per tone). Whether `scshafe-ios`
should gain a `stale` tone is an owner-session question, noted in D10.

**State.** One snapshot model (`Overview`) decoded from the interface, one
`Cache` that writes the last good snapshot to the app group container with
its `fetchedAt`, and one pure function `effective(level:at:)` shared with the
widget through a small local Swift package (`FleetpulseKit`, tests run with
`swift test` and no simulator).

**Background:** `BGAppRefreshTask` keeps the app snapshot warm when iOS
allows; like widgets, it is opportunistic and the design assumes it will often
not run.

## 10. The widget (D10)

### 10.1 What WidgetKit actually allows

From Apple's documentation ("Keeping a widget up to date" and "Updating
widgets with WidgetKit push notifications", read 2026-11-29):

- WidgetKit uses a **budget** that spreads reloads over the day. It depends on
  how often the widget is visible, its last reload time, and whether the app is
  active, and it is **per widget instance**.
- For a widget the user views often, a daily budget is **typically 40 to 70
  refreshes**, which "roughly translates to widget reloads every 15 to 60
  minutes", and "it's common for these intervals to vary". A widget on a page
  the user rarely visits gets fewer reloads.
- Timeline entries should be **at least about 5 minutes apart**; reloads can be
  coalesced.
- **Not counted against the budget:** the containing app in the foreground,
  an app intent performed from the widget (a button), animations, locale and
  accessibility changes; StandBy refreshes at a system rate. A new install
  gets more reloads for the first few days while the system learns.
- **Widget push** (APNs, `apns-push-type: widgets`, topic
  `<bundle id>.push-type.widgets`, `content-changed: true`) reloads the
  timeline like `reloadAllTimelines()`. Apple says it is **budgeted and
  delivered opportunistically, an addition to timelines and not a
  replacement**, and not available as a broadcast channel. It needs push
  capability, hence a paid membership (D11). Apple's developer forums contain
  unanswered reports of widget pushes accepted by APNs that did not reach the
  provider; I have not verified this, but it argues against relying on them.

**So:** plan for a widget that is refreshed every 15 to 60 minutes at best and
possibly much less. That is why section 3's "widget is not an alarm" and
"never green from old data" are separate design problems.

### 10.2 Design consequences

1. **The widget never trusts its own age.** Each entry carries `fetchedAt` and
   every check's `fresh_until`. The timeline provider builds not one entry but a
   series: the fetched state now, then an entry at each upcoming
   `fresh_until` within the next 60 minutes (rounded *earlier*, to the 5-minute
   floor, so a check is shown stale slightly early rather than late), and a
   final entry at `fetchedAt + 60 min` that shows the whole display as
   **unconfirmed**. These entries render at their dates without a reload, so a
   widget that is not refreshed still ages correctly. (This relies on WidgetKit
   rendering future entries on schedule as its documentation describes; M4
   confirms it on a device.)
2. **Unconfirmed is not green.** After the unconfirmed time, ok checks are
   drawn muted with the age ("seen ok 70 min ago"), the banner says "not
   refreshed", and the roll-up is never shown as plain ok.
3. **Age is always visible** and uses dynamic dates (`Text(date, style:
   .relative)`), which update without a reload.
4. **The widget fetches by itself** from the extension (`URLSession`, the
   read token in the shared keychain), and prefers the app's newer snapshot
   from the app group if there is one. Every app foreground uses the exempt
   path: it fetches and calls `reloadAllTimelines()`.
5. **Reload policy `.after(date)`** with a date about 15 minutes ahead,
   because asking for a shorter one is not honored (the 5 minute floor) and
   asking for none lets the system pick. The real cadence is measured in M4.
6. **No dependence on a server push** in v1. Optional v2: the backend sends a
   widget push on transitions so a change appears sooner when iOS allows it.

### 10.3 Families and content

| Family | Content |
| --- | --- |
| Small | The fleet roll-up (large glyph, word, count of problems) and the age. |
| Medium | Roll-up and the up-to-4 worst reporters, each a chip, name and age. |
| Large (optional, M4 if cheap) | Up to 8 reporters, worst first, with the worst check's message. |
| Lock Screen circular | Roll-up glyph and the problem count. |
| Lock Screen rectangular | Roll-up, the worst reporter's name, and its age. |
| Lock Screen inline | "2 failing · 14:05" |

Configuration in v1: none (one widget, the whole fleet). A later widget
intent can filter by group.

Tap opens the app (to the reporter if one is shown). The widget draws the same
tones as the app (`ScshafeTokens` is a separate product so the extension
need not link components it does not use).

### 10.4 What is not known until a device is used

How often iOS actually refreshes the widget for this owner, whether a widget
extension's request reaches the backend through the Tailscale VPN the same
way the app's does, and whether free-account provisioning with an app group
holds up (D11). M4's acceptance includes a debug counter of timeline loads and
their timestamps, and the numbers go into this document.

## 11. How a failure travels to the owner's eyes

**A. A check says `failing` (a backup job fails).**
Job → `PUT /v1/report` → ingest stores it, records a transition →
the next fetch carries it. The owner sees it **when the app is opened, or the
widget next refreshes (15 to 60 min typical), or never if neither
happens**. For v1 this is not an alarm. If the owner needs to hear about it
at once: D3's Telegram notifier sends a message on the transition within 15
seconds of the ticker.

**B. A reporter goes silent (the mailer's host dies).**
No report arrives. At `fresh_until` the check is `stale`; the ticker records
the transition within 15 s; the snapshot shows it; the widget, which already
holds the `fresh_until` it was given, shows it stale at that moment even if it
was not refreshed. (Visible on the phone within the widget's existing refresh
cadence, exactly like A; D3 decides whether a message is sent.)

**C. A probe target is down (the sandbox).**
The probe returns a failure or times out → `failing` with a fixed message. If
the prober itself stops, no results arrive → `stale` as in B.

**D. The backend dies or the network between it and the phone is cut.**
The app and widget get no answer. They keep the last snapshot, say "cannot
reach fleetpulse" and the age, recompute levels from `fresh_until` (so
everything goes stale on schedule), and after 60 min the widget says
"unconfirmed". Independently the dead-man's switch stops receiving the
heartbeat and alerts through its own channel (D5). Which means the one failure
mode that no part of fleetpulse can report on its own, "fleetpulse is down",
is reported by something that does not run on the same machine.

**E. The phone is off the tailnet (D4).**
Same as D, from the phone's side only: banner, aged levels, unconfirmed.

## 12. Authentication and authorization (D9)

- **Writers:** one random token per heartbeat reporter (and per prober), 256
  bits, shown once, stored on the server only as a hash. Constant-time
  comparison; revocable one by one; rotation without downtime by allowing two
  tokens per reporter for a window. A token is accepted only on `PUT
  /v1/report`, and only for the reporter or list it is bound to.
- **Readers:** one read-only token per device, stored in the phone's Keychain
  (shared with the widget). It cannot write and cannot see tokens. Every read
  is logged without the token.
- **No credentials in git.** Token hashes, the notifier credential and the
  switch URL live in the fleet's secret directory. The repository's fixtures
  use obviously fake tokens that the tests check are rejected in
  production mode.
- **Transport:** over the tailnet the transport is already encrypted; the
  service speaks HTTPS through the owner's usual door where one exists (D4),
  and the app refuses a non-https URL except loopback in debug.
- **Untrusted reporters hold nothing (D6):** their identity is the prober's
  rule, not a token.
- **A compromised heartbeat reporter** can change only its own checks (lie
  about itself), cannot read the fleet and cannot cause a different
  reporter's check to turn ok. A compromised read token reveals the fleet's
  state and nothing else.

## 13. Deployment and watching the watcher (D5)

- **Where it runs:** one always-on fleet node, deployed the way the owner's
  other services are (container image, health path `/healthz`, a backup of
  its data directory, a consistent SQLite copy as in Parley). Choice of node
  and the door in front are owner decisions (D5, D4).
- **Dead-man's switch:** the server GETs a URL every minute **only if** all
  of its own checks are within their freshness (so a wedged prober stops the
  heartbeat; a heartbeat that merely proves the process is alive is not
  enough). A service on another machine, outside the fleet's network, alerts
  when the heartbeats stop for a grace period (D5 gives the options). The
  switch's URL is a secret and lives in the fleet's secret directory.
- **Second watcher:** the app and widget, as in section 11 D.
- **Backup and restore:** the data directory holds the state; losing it loses
  history only (every check goes stale until its next report, which is the
  right outcome). Config and secrets are backed up with the fleet's usual
  secrets handling.
- **CD lane:** `dev.toml [deploy]` is `none` today. The lane (a runner-lane
  deploy workflow or autodeploy) and its owner steps are decided at M5; until
  then nothing is deployed.

## 14. Building, testing and getting it onto the phone (D11)

- **CI (GitHub, public repo):** the existing Linux job runs the repository
  checks. At M1 it adds the server's unit and contract tests. At M3 it adds a
  `macos-26` job that builds the app and widget with the Xcode 26 toolchain, runs
  `FleetpulseKit`'s `swift test` and the app's tests in the simulator
  against a dev-mode server with made-up reporters. This is how Parley's CI
  already works. The project file is generated from a spec (XcodeGen, as in
  Parley), so the Xcode project is not hand-merged.
- **Server tests (the ones that matter):** freshness engine under a fake
  clock (every boundary: exactly at `fresh_until`, never reported, clock
  moving back); ingest authorization (a token cannot write another
  reporter's check, an unknown check refuses the whole request); the prober
  against hostile fake targets (oversize, slow, malformed, lying about
  itself); config validation (a typo is a refusal to start); the JSON
  contract against the fixtures in this document.
- **App and widget tests:** snapshot decoding from fixtures; the shared
  `effective(level:at:)`; the timeline provider's entry series (staleness
  entries, the unconfirmed entry, rounding earlier); view states (all four
  levels, unconfirmed, unreachable, empty) as snapshot images, using the same
  snapshot approach as `scshafe-ios`.
- **Signing and delivery** are the owner session's work (the brief). The
  options (free Apple ID build that expires in 7 days; paid membership with
  TestFlight, whose builds last 90 days, and push) are in D11.

## 15. Milestones

Each is a PR (or a few), each ends with `./scripts/verify` and `dev check .`
green and CI green. "Owner step" marks what only the owner session can do.

| M | What | Done when |
| --- | --- | --- |
| M0 | This design accepted; D1 to D12 answered. | The owner has answered the decisions in the PR; the design is updated to match. |
| M1 | Server core: config schema and validation, store, ingest with authorization, freshness engine, snapshot and history API, `fleetpulse` self-reporter, dev mode with made-up reporters. Image builds locally. | Tests above pass under `./scripts/verify`; `GET /v1/overview` from dev mode matches the contract in section 8. |
| M2 | Prober (`http`, `tcp`, `command`), the dead-man's heartbeat, the optional Telegram notifier (D3). | Hostile-target tests pass; a stopped prober makes its checks stale in the dev server. |
| M3 | `FleetpulseKit` and the app: overview, detail, settings, cache, the not-reachable state, the clock-skew warning. Sui components. macOS CI job. | App tests pass in the simulator against the dev server; every state has a snapshot test. |
| M4 | The widget: timeline provider, all families, unconfirmed state, a debug counter of timeline loads. | Provider tests pass; on the owner's phone: the real cadence measured and recorded here, staleness shown on schedule in a widget left alone for 90 min. **Owner step: a build on the phone.** |
| M5 | Deploy and the first reporters: the server on its node, the dead-man's switch armed, the first reporter live (the assistant's sandbox VM, checked from outside, section 5.2). | **Owner steps:** node, door, tokens, config, switch, runner if the lane needs one. The owner sees the first check on the phone, then the check is broken on purpose and turns stale/failing on the phone and, if D3 says so, in Telegram. |
| M6 | More reporters, one at a time, each with its declaration reviewed against section 8.3. | Each reporter shown, aged and dead-man tested once. |
| v2 | Candidates only, not planned: APNs alerts (needs the paid membership), widget push, widget configuration by group, history charts. | Owner decides after living with v1. |

The sandbox VM is the first reporter because it is the case the design is for:
an untrusted target, no credential, checked from outside. If its checks need
information the sandbox does not yet expose, M5 starts by deciding what, with
the owner session.

## Owner decisions

Twelve decisions, one per question in the brief. Each has my recommendation,
the alternatives and what choosing costs. None is decided here. Two of the
recommendations (D3 and the first reporter in D12) agree with the owner
session's own stated opinion; I give my reasons so that the owner can check
them rather than take the agreement as given.

### D1. Backend: our own small service, or an open-source tool behind our interface

**Recommendation: our own small service (Python, Starlette, SQLite), with the
interface in section 8 as the contract.** About a thousand lines, mostly the
freshness engine, ingest authorization and the prober. Because the app talks
only to our interface, this can be swapped for an adapter over one of the
tools later without an app release; that is a real option, not a hedge.

What I found (current READMEs and source, 2026-11-29; versions from GitHub
releases):

| | Gatus v5.38.0 | Healthchecks v5.0.3 | Uptime Kuma 2.5.12 |
| --- | --- | --- | --- |
| Licence | Apache-2.0 | BSD-3-Clause | MIT |
| Stack | Go, one binary, YAML config | Python and Django; PostgreSQL or MySQL in production (SQLite for development); a separate `sendalerts` process must run | Node.js, own database; no REST status API in the sources I read |
| Receives pushes | "External endpoints": `POST /api/v1/endpoints/{key}/external?success=&error=&duration=` with a bearer token **per endpoint**; a `heartbeat.interval` (min 10 s) raises an alert when nothing arrives | Ping URLs per check (`/<uuid>`, `/start`, `/fail`, body logged), period plus grace; a slug URL needs a project-wide key, so use a UUID per check; ping rate more than 5/min per check is discouraged | A push monitor: `GET/POST /api/push/<token>?status=up|down&msg=&ping=` |
| Probes from outside | Yes, many types, config as code | No (it receives, it does not probe) | Yes, many types, through its UI |
| Read API for our app | `GET /api/v1/endpoints/statuses` (read-only JSON) | `GET /api/v3/checks/` with read-only API keys: `status`, `last_ping`, `next_ping`, `grace` | Its UI uses a WebSocket; the router I read has push and badge routes only (status pages may have JSON; not checked) |
| Levels | success true/false; no warning level in what I read | up / down / grace (/ paused / new, from memory) and an explicit `/fail`; no warning level | up / down / pending / maintenance |
| Several facts per reporter | One endpoint per fact; grouped by name | One check per fact | One monitor per fact |

What each would give: probes and alert integrations already written, a web UI
for free, years of use. What each would cost: none has a `warning` level, a
`stale`-vs-`failing` distinction, or a per-reporter roll-up in the form this
design wants, so an adapter has to build them (and then the part we run is an
adapter plus a tool plus its database, more than the thing it replaces);
"reporter cannot speak for another" holds only by keeping one token or UUID
per fact and never using a shared key; their alert paths are separate from
ours; their configuration is another file format to keep outside git; and
upgrading a general tool is work we would own. Gatus is the closest fit (token
per endpoint, heartbeat, read JSON), and the one I would pick if the owner
wants an existing tool. Healthchecks is a clean heartbeat model but cannot
probe a sandbox from outside. Uptime Kuma has no usable read interface in what
I read.

Alternatives: **Gatus behind an adapter** (second choice; add an M1 spike
that confirms how it reports a missed heartbeat), **Healthchecks behind an
adapter** (if cron-style jobs dominate the fleet), **Uptime Kuma** (not
recommended).

### D2. How a status arrives: heartbeat, probe, or both

**Recommendation: both, by reporter kind.** A reporter that can hold a token
and runs on its own schedule sends (heartbeat); a target that is untrusted, or
not ours to modify, is probed. Silence is noticed the same way for both: no
fresh result by `fresh_until` makes the check `stale` (sections 5, 6).

Alternatives: **heartbeat only** (simplest server, but the sandbox cannot take
part without a credential, and a dead reporter has to be noticed by absence
alone); **probe only** (the backend needs a path to every target and
credentials to ask some of them, and facts only the reporter knows, such as
"the last backup finished", have to be exposed as probes). Cost of both: two
code paths; kept small because both end in the same ingest function.

### D3. Alarms in v1

**Recommendation: the app is the overview; alarms stay on Telegram. Add a small
optional notifier that sends a Telegram message when a check changes to
`failing` or `stale` (at most one message per check per hour, one summary on
recovery) in M2, switched on by the owner.** Reasons: the widget cannot be an
alarm (section 10.1); iOS push alerts need a paid membership, a push key and
signing, all owner steps (D11), and push is not needed for the value of v1;
Telegram is where the owner already looks. The gap this leaves without the
notifier: a failure only fleetpulse can see would reach the owner only when
the phone is looked at. That is why I propose the notifier. It needs a bot
credential, which is an owner step and a secret outside git.

Alternatives: **overview only, no notifier** (least to build, the gap above);
**APNs alerts from the backend** (the right long-term alarm; blocked on D11,
adds device-token handling and a push key; can be added in v2 without changing
the interface); **both Telegram and APNs** (belt and braces, double the
maintenance).

### D4. How the phone reaches the backend

**Recommendation: over the tailnet only**, through the same kind of door the
owner's other services use. Nothing is exposed to the internet. Off the
tailnet, the app and widget show the last snapshot aged, a "cannot reach
fleetpulse" banner, and the widget becomes "unconfirmed" after 60 minutes
(sections 9, 10, 11 E). It is the behavior the brief asks for ("say so when
they could not refresh").

Alternatives: **a public hostname with the read token** (works from anywhere,
including mobile data; costs an internet-facing service whose failure mode is
the owner's fleet state being readable by anyone with the token, and a new
part to keep patched); **tailnet plus a public read-only relay of the snapshot
only** (the widget works from anywhere; costs a second deploy and publishes
fleet state to a third party's host). One thing to confirm on a device in M4:
that the widget extension's traffic goes through the Tailscale VPN like the
app's. If it does not, this decision is reopened.

### D5. Where the backend runs and what watches it

**Recommendation: one always-on fleet node, deployed like the owner's other
services, watched by (a) a dead-man's switch on another machine outside the
fleet's network that alerts when the heartbeat stops, and (b) the app and
widget saying so when the backend does not answer.** The node is the owner's
choice. The switch must not share fate with the backend: not the same
machine, not the same power and network, not only reachable through the
tailnet. A hosted heartbeat service on its free tier is enough, the only data
it holds is a URL and a name; the owner may prefer a second machine instead.

Alternatives: **a second fleet node probes `/healthz` and alerts through
Telegram** (no outside service; the two nodes may still share a power or
network failure, and the watcher is part of the fleet to maintain);
**a self-hosted Healthchecks or Gatus on another machine** as the switch
(more to run, no outside party); **the app alone** (not enough: it only works
when someone looks). Which node, and which switch, are questions for the
owner.

### D6. Untrusted reporters

**Recommendation: probe them from outside.** The sandbox holds only a
restricted public key (if the `command` probe is used) or nothing at all (if
`http` or `tcp` is enough). The prober decides the level from parsed fields
and fixed messages (section 5.2); the sandbox's text never reaches the owner.

Alternatives: **a write-only token scoped to the sandbox's own checks**
(allowed by the brief: "they can state only their own checks and nothing
else"; weaker, because the token sits where an attacker would look for it and
the sandbox can lie about itself; its blast radius is limited to its own
checks); **both** (probe for what can be seen from outside, and a token for
facts only the inside knows, with the output labeled as self-reported). The
second is where I would go if the outside view turns out too thin; the design
supports it without changes. Cost of the recommendation: a sandbox's internal
state that is not visible from outside cannot be checked.

### D7. How a project declares its checks, and agents without network access

**Recommendation: declared in the fleet configuration, outside this
repository, by the owner session, as a TOML file the server validates.** A
check that is not declared cannot be reported and a declared check that never
reports is `stale` from the first day, so a broken reporter cannot hide by
never starting. A project (or its agent) that has a real fact to publish asks
for it with `request file fleetpulse` in words ("the nightly export finished
in the last 26 hours"); the owner session adds the declaration and a token.
The agent is not given network access to the backend. Because the brief says
real check lists stay out of the repository, a declaration file in each
project's own repository is not used.

Alternatives: **declarations in each project's repository** (nearest to the
code; but the owner's rule against real check lists in public repositories
makes it wrong for the public ones, and it needs a sync step to the server);
**reporters declare themselves on first report** (no owner step; but a check
that never reports is invisible, which breaks "silence is a failure", and a
typo creates a phantom). Cost of the recommendation: every new check is an
owner-session edit; for a few dozen checks I consider that acceptable.

### D8. Data model

**Recommendation: as in section 6.** Four levels (`ok`, `warning`, `failing`,
`stale`); severity order failing, stale, warning, ok; `fresh_for` per check,
default three times its report interval; history is all transitions for 90
days and the latest state; raw reports are not kept.

Alternatives: **stale below warning** (if the owner thinks a quiet reporter is
less serious than a degraded one; it changes only the sort order and
roll-up); **a separate `unknown` level for "never reported"** (more precise,
a fifth thing to read; I fold it into `stale` with a reason); **longer or
shorter history** (1 year of transitions is still under 1 MB; raw reports
would grow with report frequency and are only useful for debugging);
**`fresh_for` as a fixed fleet default** (simpler; wrong for a daily job).

### D9. Who may write, who may read

**Recommendation: a hashed bearer token per heartbeat reporter (write, own
checks only), a token per prober scoped to explicit reporters, and one
read-only token per device in the Keychain** (section 12). Simple, revocable,
works for a widget extension without a login flow.

Alternatives: **the owner's identity provider for readers**, as Parley does
(an OIDC sign-in through the door; reuses the existing login and revocation;
the widget has to refresh tokens inside an extension with a few seconds to run,
which is fragile, and its refresh tokens can expire while the app is unused);
**the tailnet identity as the only reader check** (nothing to manage, but any
process on the tailnet that can reach the service can read, and the app has
nothing to hold); **mutual TLS** (strong, heavy to run on a phone).

### D10. The widget

**Recommendation: as in section 10.3** (small, medium, optional large, three
Lock Screen families; one unconfigured widget for the whole fleet in v1;
future entries for each `fresh_until`; "unconfirmed" after 60 minutes; age
always shown; the timeline's `.after` date about 15 minutes ahead). The limits
that drive this are quoted in 10.1.

To decide with it: **(a) how stale tones look.** Sui has no stale tone;
proposal in section 9 (danger palette, clock symbol, the word "Stale"); a
`stale` tone in `scshafe-ios` is the alternative and an owner-session
change. **(b) the unconfirmed time**: 60 minutes (the top of Apple's typical
15 to 60 minute range) is my proposal; 30 shows "not refreshed" often,
because the widget is often not refreshed that quickly. **(c) a configurable
widget by group in v1**: skipped to keep M4 small.

Alternatives: **a single small widget plus Lock Screen only**; **an
interactive widget with a refresh button** (a tap performs an app intent,
which is exempt from the budget, so it is a useful manual refresh; a small
addition I would include if the owner wants it).

### D11. Getting the app onto the phone

**Recommendation: CI builds and tests unsigned in the simulator on every PR
(as Parley does); signed builds are made by the owner. The paid Apple
Developer Program with TestFlight is what I recommend if D3 or v2 push will
ever be wanted; until then the free route works for development.** What I
found: a free account's provisioning expires after **7 days** (the app stops
launching until rebuilt), allows only a few App IDs per week (each widget
extension counts), and cannot sign the push capability; a paid membership
(about $99 a year) gives TestFlight (each build lasts **90 days**) and APNs.
The widget needs an app group, which a free account can sign according to one
source I read; one forum report describes a widget keeping an expired free
profile, so I would not rely on the free route for a widget that has to be
reliable. Parley's own design notes the same paid-membership question as
open (its P-Q1); its state is not stated here because I cannot see it.

Alternatives: **free Apple ID, direct builds** (no cost; reinstall weekly; no
push; the widget goes dark when the profile lapses, which for a health
widget is the failure it is meant to prevent); **paid, direct installs to
registered devices** (no TestFlight; 1 year); **paid, TestFlight** (my pick).
Owner steps in either case: the account, the bundle ids and app group, the
signing, the first install. CI never holds signing material.

### D12. The first reporters and milestones

**Recommendation: milestones M0 to M6 as in section 15.** Reporters in
order: (1) the `fleetpulse` self-reporter, free with M1; (2) the assistant's
sandbox VM, checked from outside, because it is the case that decides whether
the design is right: no credential, an untrusted target, a probe (this is also
the owner session's suggestion); (3) one project that is a heartbeat reporter
with a real "does its job" fact (a nightly job), to prove the token path; then
the rest one at a time. **The app does not wait for M5:** M3 and M4 run
against the dev-mode server's made-up reporters, so the phone side can be
tried before any deploy.

Alternatives: **backend and one real heartbeat reporter first, sandbox
later** (an easier first deploy, and the hard case is left until the system
is already in use); **the app first on fixtures** (no real data; nothing to
learn about the real cadence until M4 on a device anyway); **a thinner v1
(M1, M3, M5 only), the widget after** (the widget is the part with the most
unknowns, so doing it last delays learning; doing it first delays the
overview).

## What I need from the owner session

Nothing until the design is accepted. After that, in order of when they block:

- **M0:** answers to D1 to D12.
- **M3 / M4:** a decision on the Apple account (D11) and a signed build on
  the phone for M4's measurement.
- **M5:** the node, the door, the tokens and fleet configuration, the
  dead-man's switch, the runner or lane for `dev.toml [deploy]`, the Telegram
  bot credential (if D3), and for the sandbox: the restricted key or the
  health endpoint to probe.

## Sources read for this design

Read 2026-11-29. Version numbers are the GitHub "latest release" at that date.

- Apple, "Keeping a widget up to date" and "Updating widgets with WidgetKit
  push notifications" (WidgetKit documentation).
- Gatus README (external endpoints, heartbeat, storage, API), TwiN/gatus
  v5.38.0, Apache-2.0.
- Healthchecks docs (`http_api`, `api`, self-hosted), healthchecks/healthchecks
  v5.0.3, BSD-3-Clause.
- Uptime Kuma README and `server/routers/api-router.js`, louislam/uptime-kuma
  2.5.12, MIT.
- `scshafe/scshafe-ios` (README, `Package.swift`, tones and components) and
  `scshafe/parley` (`docs/DESIGN.md`, CI, relay layout) for the shapes this
  design reuses. `scshafe/mailroom-ios` is not visible to this agent (404), so
  it was not read.
- Apple developer forum posts and third-party articles on free-account
  provisioning and TestFlight expiry (secondary sources; D11 says so).

Not verified: the Healthchecks status values other than `up`; how Gatus
reports a missed heartbeat as distinct from a failing result; Uptime Kuma
status-page JSON routes; whether widget extensions use the Tailscale VPN;
actual widget refresh cadence on the owner's phone; App Group signing under a
free account. M1 and M4 settle the last three; each is flagged where it
matters.
