# fleetpulse: design

Status: **accepted 2026-11-30**, with the owner's changes to D3, D5, D6, D10
and D11, recorded in [Owner decisions](#owner-decisions). The brief
([brief.md](brief.md)) is fixed; this document is the designer's and is kept in
step with the code.

The owner's direction for the whole design (D6): he cares less about hostile
reporters than about **errors, outages and reliability, making sure things stay
online**. Defences against a lying or hostile reporter are therefore kept
proportionate and simple, and the effort goes into catching outages and errors.

The decisions (D1 to D12, one per open question in the brief) are all made.
Section headings say which decision a part depends on.

Nothing here names a real host, address, account, check or status. Examples
use made-up reporters (`demo-mailer`, `demo-sandbox`). The tailnet is written
`<tailnet>`.

## 1. What it is

A small backend collects what the owner's reporters say about themselves (or
what it finds out about them from outside). An iOS app and a home-screen
widget show the result. The product is one sentence: **at a glance, is
everything doing its job, and how old is what I am looking at.**

It also tells the owner when something breaks: the backend sends iOS push
notifications (APNs) on a change to `failing` or `stale` (D3). Not in scope:
graphs, metrics storage, logs, anything that acts on a reporter (restart, fix).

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
  A **prober** is the process that asks; it may run on a different machine
  from the backend (5.2).

## 3. How the brief's points are met

| The brief says | The design |
| --- | --- |
| Silence is a failure | Every check has `fresh_for`. The backend computes the level a check *has now* from the time of its last report: past `fresh_until`, it is `stale`, whatever it last said. Nothing is `ok` by default: a check that has never reported is `stale` ("never reported"), so a forgotten or broken reporter is visible from the day it is declared (sections 6, 7). |
| The collector is itself watched from elsewhere | **Partly, by the owner's decision (D5).** The backend reports its own checks like any reporter, and the **app alone** watches the backend: the app and widget say so when it does not answer. There is no dead-man's switch, no hosted service and no second watcher. The remaining gap is stated in section 13: a dead backend sends no push and looks like "cannot reach". |
| Never green from old data | Every row shows its age. The server computes levels; the app and the widget recompute them from `fresh_until` on the phone, so a snapshot ages correctly offline. A snapshot older than the refresh limit makes the whole display "unconfirmed": ok is drawn muted with its age, never as plain green (sections 9, 10). |
| A widget is not an alarm | The widget does not pretend to be one. The alarm path is an APNs push from the backend when a check turns `failing` or `stale` (D3). WidgetKit's real limits are in section 10. |
| Checks mean "it does its job" | The registry holds named facts with a description and a `fresh_for` that is the job's own period, not "process exists". Liveness-only checks are discouraged in the declaring guide (section 8.3). |
| Untrusted reporters get no credentials | Probe reporters hold nothing: a prober checks them from outside and decides the level itself from fixed fields it parses (D6, section 5.2). The defences are small by design. |
| A reporter cannot speak for another | A reporter's token is bound to its reporter id (or, for a prober, to an explicit list). The server derives the reporter from the token, never from the body, and refuses any check that is not that reporter's (section 12). |

## 4. Architecture

```
 heartbeat reporters ──PUT report (bearer token)──┐
 (projects, jobs, VMs that may hold a token)      │
                                                  ▼
 local probe targets ◄── asked ─────┌───────────────────────────┐
 (on the backend's machine)         │  fleetpulse server        │──► APNs ──► the phone
                                    │  ingest · freshness ·     │   (alert push on
                                    │  local prober · push ·    │    failing / stale)
 remote prober (on the target's     │  SQLite                   │
 machine, e.g. the sandbox's host) ─┤                           │
   PUT report, own token ──────────►└─────────────┬─────────────┘
   asks its targets from there                    │ GET /v1/overview (read-only token)
                                                  │ over the tailnet
                                       ┌──────────┴──────────┐
                                       ▼                     ▼
                                   iOS app              widget (own fetch)
                                       └── shared snapshot (app group) ──┘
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
5. **Push**: on a transition to `failing` or `stale` (and on recovery), sends
   an APNs alert to the registered device (section 11).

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

A probe reporter sends nothing. A **prober** asks. This is the only way a
sandbox that **must hold no fleet key** can take part (the fleet's rules
require it, and it is also the lightest option), and it is the better way to
check a site or a VM for another reason: a dead reporter cannot report that it
is dead, but it cannot be silent to a probe either.

**Where the prober runs (D5, D6).** The assistant's sandbox VM lives on a
different machine from the backend and is reachable only from the machine that
hosts it. So the same program runs in two modes: *inside the server* for
targets the backend's machine can reach, and as a **remote prober**
(`fleetpulse-prober`, a small separate process) on the target's host. A remote
prober asks its targets from there and reports to the backend over the tailnet
with `PUT /v1/report`, using a token scoped to the reporters it is assigned
(8.1). It holds that token and nothing else. The target holds nothing. A remote
prober that stops is noticed like any silence: its checks go `stale`.

Probe kinds in v1, each declared in the configuration with its own schedule,
timeout and rule:

- `http`: GET a URL; the rule maps the status code and, optionally, a small
  JSON body to a level. The body is parsed against a fixed schema, capped at
  4 KB; anything else is a `failing` result with a fixed message.
- `tcp`: connect to a port.
- `command`: run a fixed, read-only command on the target over SSH with a key
  that the target restricts to that one command (a forced command). The
  target holds only the prober's *public* key. Nothing on the target can
  reach the fleet, and the output is data, never code (below).

What a probe accepts from a target (kept simple, per D6):

- The **level is decided by the prober's rule**, from parsed fields, not from
  text the target wrote. The **message** is a fixed string per outcome
  (`"ok"`, `"no answer"`, `"unexpected value"`) plus at most one number.
- Size and time are capped (4 KB, a timeout). A target that returns garbage or
  hangs is a `failing` check, not a problem for the prober.
- A probe that cannot run at all (the prober is down, the network is cut) does
  not produce `ok`: no result arrives, the check goes `stale`. So the prober's
  own silence is caught by the same rule as everyone's.

What a probe can see from outside is limited to what is observable from
outside: reachability, an answering health endpoint, a timestamp or counter
the target exposes read-only, the age of an effect the target has on the
world. The design does **not** pretend a sandbox's internal state can be
vouched for by the sandbox. For the owner's assistant sandbox, which facts to
probe depends on what the sandbox exposes; that is decided with the owner
session in M5 (section 15). The design fixes the mechanism.

### 5.3 The backend as a reporter

The server has a reporter of its own, `fleetpulse`, with checks such as "the
database accepts writes", "the local prober's last cycle finished within its
interval", "the last APNs push was accepted" and "unexpected reports". It uses
the same freshness engine, so a stalled prober is a stale check, not a quiet
omission. (It cannot report that the whole server is down; section 13.)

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
  This is for history and the push alerts; the API never waits for it, because it
  computes the level from the clock on each request.
- **Prober:** an asyncio loop, one task per probe with a timeout. In the
  server it feeds ingest directly; as `fleetpulse-prober` on another host it
  does the same through `PUT /v1/report`, so there is one probe
  implementation and one ingest path. The remote prober reads a small TOML of
  its own (its targets, its backend URL, its token file).
- **Push (D3):** on a transition of a check's effective level to `failing` or
  `stale`, and when a reporter returns to `ok`, the server sends an APNs alert
  to every registered device. De-duplication: at most one alert per check per
  15 minutes while it stays bad, and one "recovered" per check. A failed push
  is a check of the `fleetpulse` reporter, not a silent drop. The APNs client
  is behind an interface with a fake used in all tests and in dev mode; the
  real one needs the owner's key (section 14, M2).
- **Configuration** lives outside git: a TOML file (reporters, checks, probe
  rules, `fresh_for`) and a directory of secret files (token hashes, the APNs key and
  its key and team ids), mounted into the container. The repository holds only a schema, a fully
  made-up example file, and the code that validates both. Real files are the
  owner's; the server refuses to start on a config it cannot validate. The
  configuration is one central file (D7).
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

- The reporter is the token's reporter. A prober's token names the reporters it
  may speak for (the remote prober's targets), and the body then carries
  `"reporter": "<id>"`, which must be in that list.
- `level` is `ok`, `warning` or `failing`. `stale` cannot be reported.
- `message` is at most 200 characters, plain text, shown as text only.
- Any check id that is not declared for that reporter makes the whole request
  `422` with the ids named, and counts toward the `fleetpulse` reporter's
  "unexpected reports" check (so a typo does not look like silence in the
  wrong place, and it is noticed). A partial write never happens.
- Idempotent: the same body twice is harmless; reports carry no sequence.
- Limits: 64 KB body.

Probe assignments (prober tokens only): `GET /v1/probes` returns the probes
the central configuration assigns to that prober (reporter, check, kind, period,
timeout, parameters). A remote prober learns its work from here, so the
configuration stays in one place; it refreshes every 5 minutes and keeps its
current probes if the fetch fails.

Device registration for push (the read token's holder only):
`POST /v1/devices {token, environment}` and `DELETE /v1/devices/{id}`, as in
Parley (`environment` is `sandbox` or `production`; a `410` from APNs forgets
the device). The push payload carries a fixed alert prefixed with the reporter's display
name (D3), and the reporter's and check's ids, never the check's name or
message text, because pushes pass through Apple. Changes
within 5 seconds are batched, more than three become one summary, and the same
check is not pushed again for 15 minutes.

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
  widget through a keychain access group), notification permission and the
  registered device, the time of the last successful refresh, and the
  clock-skew warning.
- **Not reachable.** When a refresh fails the app keeps showing the last
  snapshot, dimmed, under a `SuiBanner` ("Cannot reach fleetpulse. Showing
  data from 25 min ago."), and every level is recomputed from `fresh_until`.
  It never clears the screen (that hides information) and never leaves levels
  as if current.

**Levels as tones.** `ok`, `warning` and `failing` map to Sui's `ok`, `warn`
and `danger` tones. Sui has no stale tone. Stale needs to be loud (it is a
problem) and distinguishable from failing (we do not know vs we know it is
bad). Decided (D10): tone `danger`'s palette with a distinct symbol
(`clock.badge.exclamationmark`) and the word "Stale"; colour is never the
only signal (Sui already guarantees a symbol per tone). No change to
`scshafe-ios`.

**State.** One snapshot model (`Overview`) decoded from the interface, one
`Cache` that writes the last good snapshot to the app group container with
its `fetchedAt`, and one pure function `effective(level:at:)` shared with the
widget through a small local Swift package (`FleetpulseKit`, tests run with
`swift test` and no simulator).

**Notifications.** The app registers for push once the owner allows them
(entitlement `aps-environment`, the environment taken from the embedded
profile, as Parley does). A tap on a push opens the reporter. The app suppresses
the banner for a check already on screen.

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
6. **Alert pushes (D3) are separate from widget pushes.** A visible APNs alert
   reaches the owner at once; it does not refresh the widget. Widget pushes
   (`content-changed`) stay a possible v2 addition.

### 10.3 Families and content

| Family | Content |
| --- | --- |
| Small | The fleet roll-up (large glyph, word, count of problems) and the age. |
| Medium | Roll-up and the up-to-4 worst reporters, each a chip, name and age. |
| Large | Up to 8 reporters, worst first, with the worst check's message. |
| Lock Screen circular | Roll-up glyph and the problem count. |
| Lock Screen rectangular | Roll-up, the worst reporter's name, and its age. |
| Lock Screen inline | "2 failing · 14:05" |

Configuration in v1: none (one widget, the whole fleet; no group filter,
D10). **A refresh button** on the Medium and Large families: a tap performs an
app intent, which Apple documents as not counted against the budget, so it is a
reliable manual refresh.

Tap opens the app (to the reporter if one is shown). The widget draws the same
tones as the app (`ScshafeTokens` is a separate product so the extension
need not link components it does not use).

### 10.4 What is not known until a device is used

How often iOS actually refreshes the widget for this owner, whether a widget
extension's request reaches the backend through the Tailscale VPN the same
way the app's does, and whether the widget extension runs well on the owner's
phone. M4's acceptance includes a debug counter of timeline loads and
their timestamps, and the numbers go into this document.

## 11. How a failure travels to the owner's eyes

**A. A check says `failing` (a backup job fails).**
Job → `PUT /v1/report` → ingest stores it and records a transition → the
server sends an APNs alert (fixed text with the reporter's name, the check's id) → the owner's phone
shows it at once. The snapshot carries it to the app and, at its next refresh,
the widget.

**B. A reporter goes silent (the mailer's host dies).**
No report arrives. At `fresh_until` the check is `stale`; the ticker records the
transition within 15 s and sends the same alert. The widget, which already holds
the `fresh_until` it was given, shows it stale at that moment even if it was
not refreshed.

**C. A probe target is down (the sandbox).**
The prober gets a failure or times out → `failing` with a fixed message → as A.
If the prober (local or remote) stops, no results arrive → `stale` → as B.

**D. The backend dies, or the network between it and the phone is cut.**
No push can be sent by a dead backend, so the owner is **not told**. The app and
widget get no answer; they keep the last snapshot, say "cannot reach
fleetpulse" and the age, recompute levels from `fresh_until` (so everything goes
stale on schedule), and after 60 min the widget says "unconfirmed". This is the
accepted gap (D5): fleetpulse's own death is noticed only when the owner looks
at the app or widget, and looks like "cannot reach". Section 13 states it.

**E. The phone is off the tailnet (D4).**
Same as D, from the phone's side only: banner, aged levels, unconfirmed. Alert
pushes still arrive (APNs does not need the tailnet) if the backend is up.

## 12. Authentication and authorization (D9)

- **Writers:** one random token per heartbeat reporter (and per prober), 256
  bits, shown once, stored on the server only as a hash. Constant-time
  comparison; revocable one by one; rotation without downtime by allowing two
  tokens per reporter for a window. A token is accepted only on `PUT
  /v1/report`, and only for the reporter or list it is bound to.
- **Readers:** one read-only token per device, stored in the phone's Keychain
  (shared with the widget). It cannot write and cannot see tokens. Every read
  is logged without the token.
- **No credentials in git.** Token hashes and the APNs key live in the fleet's secret directory. The repository's fixtures
  use obviously fake tokens that the tests check are rejected in
  production mode.
- **Transport:** over the tailnet the transport is already encrypted; the
  service speaks HTTPS through the owner's usual door where one exists (D4),
  and the app refuses a non-https URL except loopback in debug.
- **Untrusted reporters hold nothing (D6):** their identity is the prober's
  rule, not a token.
- Kept simple on purpose (D6): a token binds a reporter to its own checks, and
  that is the whole defence. There is no per-token rate limiting or anomaly
  detection; a misbehaving reporter shows up as noisy or failing checks, which
  is what the owner is watching for anyway.

## 13. Deployment and what watches the backend (D5)

- **Where it runs:** the owner's production machine, the always-on node where
  his other deployed services run, deployed the way they are (container
  image, health path `/healthz`, a backup of its data directory with a
  consistent SQLite copy as in Parley). The door in front is the owner's usual
  one (D4).
- **The remote prober** runs on the machine that hosts the assistant's sandbox
  (the sandbox is reachable only from there), as a small service or a systemd
  unit there, and reaches the backend over the tailnet. Installing it and its
  token is an owner step (M5).
- **What watches the backend: the app alone** (D5). The app and the widget say
  "cannot reach fleetpulse" with the age of the last data, and age every level
  on the phone. There is no dead-man's switch, no hosted service and no second
  watcher.
- **The remaining gap, plainly:** if the backend dies or cannot be reached, no
  push is sent, because the thing that sends pushes is the thing that died. The
  owner finds out only by opening the app or looking at the widget, where it
  shows as "cannot reach fleetpulse" (and, on the widget, "unconfirmed" after
  60 minutes). A failure in the checked fleet that happens while the backend is
  down is not seen at all until it is back. This was accepted knowingly; the
  design does not hide it. It can be closed later without changing the interface
  (an external heartbeat watcher is the usual way).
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
  already works. CI is unsigned and never holds signing material. The project file is generated from a spec (XcodeGen, as in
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
- **Signing and delivery (D11)** are the owner's. The owner has a paid Apple
  Developer Program membership and installs **directly from his MacBook Air**
  (8 GB of memory); no TestFlight for now. That Mac must be shown early to
  build the app and widget at all, so the first thing in the app milestone is
  an owner step with exact instructions (`docs/air-build.md`, written in M3
  with the project) that builds the generated project on the Air and reports
  the result and the build time before any more app work. The project is kept
  light for it: no large dependencies, `swift test` for the logic package, and
  nothing that needs more than a normal Xcode build.
- **Push keys:** the APNs key is the owner's, a secret outside git. The server
  side is built and tested against a fake APNs until it is placed (M2).

## 15. Milestones

Each is a PR (or a few), each ends with `./scripts/verify` and `dev check .`
green and CI green. "Owner step" marks what only the owner session can do.

| M | What | Done when |
| --- | --- | --- |
| M0 | This design accepted, D1 to D12 decided (2026-11-30). | Merged. |
| M1 | Server core: config schema and validation, store, ingest with authorization, freshness engine, snapshot and history API, `fleetpulse` self-reporter, dev mode with made-up reporters. Image builds locally. | Tests above pass under `./scripts/verify`; `GET /v1/overview` from dev mode matches the contract in section 8. |
| M2 | Probers (`http`, `tcp`, `command`) in the server and as `fleetpulse-prober`, device registration, the push sender (transitions, de-duplication, recovery) against a fake APNs with the real HTTP/2 client tested against a local HTTP/2 fake. | Hostile-target tests pass; a stopped prober makes its checks stale; a transition produces one push in the fake. **Owner step, later:** the APNs key. |
| M3 | **First, an owner step: the Air build test.** Then `FleetpulseKit` and the app: overview, detail, settings, notifications, cache, the not-reachable state, the clock-skew warning. Sui components. macOS CI job. | The owner has built the generated project on the Air and reported time and result; app tests pass in the simulator against the dev server; every state has a snapshot test. |
| M4 | The widget: provider, all families, refresh button, unconfirmed state, a debug counter of timeline loads. | Provider tests pass; on the owner's phone the real cadence is measured and recorded here, and staleness shows on schedule in a widget left alone for 90 min. **Owner step: a build on the phone.** |
| M5 | Deploy and the first reporters: the server on the production machine, the remote prober on the sandbox's host, the first reporter live (the assistant's sandbox VM, checked from outside). | **Owner steps:** door, tokens, config, the APNs key, the prober's install, the runner if the lane needs one. The owner sees the first check on the phone, breaks it on purpose, and gets a push. |
| M6 | More reporters, one at a time, each with its declaration reviewed against section 8.3. | Each reporter shown, aged, and push-tested once. |
| v2 | Candidates only: widget push, an external watcher for the backend (closing the gap in section 13), group filter, history charts. | The owner decides after living with v1. |

The sandbox VM is the first reporter because it is the case the design is for:
an untrusted target, no credential, checked from outside. If its checks need
information the sandbox does not yet expose, M5 starts by deciding what, with
the owner session.

## Owner decisions

All twelve were decided by the owner on **2026-11-30**, one at a time. Each entry
records the decision first, then what it costs and the alternatives that were
not chosen. Where the owner changed my recommendation (D3, D5, D6, D10, D11)
the entry says so and the design follows the decision. The owner's note on D6
applies to the whole design: **errors, outages and reliability matter more than
hostile reporters**, so the defences against a lying reporter stay small and
the effort goes into catching things that are down.

### D1. Backend: our own small service, or an open-source tool behind our interface

**Decided 2026-11-30: our own small service (Python, Starlette, SQLite), as
recommended, with the interface in section 8 as the contract.** About a thousand lines, mostly the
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

Alternatives (not chosen): **Gatus behind an adapter** (second choice; add an M1 spike
that confirms how it reports a missed heartbeat), **Healthchecks behind an
adapter** (if cron-style jobs dominate the fleet), **Uptime Kuma** (not
recommended).

### D2. How a status arrives: heartbeat, probe, or both

**Decided 2026-11-30: both, by reporter kind, as recommended.** A reporter that
can hold a token and runs on its own schedule sends (heartbeat); a target that
is untrusted, or not ours to modify, is probed. Silence is noticed the same way
for both: no fresh result by `fresh_until` makes the check `stale` (sections 5,
6). Cost: two code paths, kept small because both end in the same ingest
function. Alternatives (not chosen): heartbeat only; probe only.

### D3. Alarms in v1

**Decided 2026-11-30 (changed from the recommendation): iOS push from the
backend in v1 (APNs). The Telegram notifier is dropped.** The app is the
overview and the push is the alarm. The owner already has a paid Apple Developer
Program membership. The push key is an owner step and a secret outside git; the
server side is built and tested against a fake APNs until it is placed (M2, M5).
Design consequences: the push sender and device registration (sections 7, 8.1),
notification handling in the app (section 9), the failure path (section 11), and
the entitlement in the build (section 14). The pushed text is fixed and never
carries a check's name or message, because pushes pass through Apple.
**Decided 2026-11-30 (follow-up): the push shows the reporter's name** (its
display name from the configuration), as "<reporter>: A check is failing"; only
the reporter's name, never the check's name or detail. A summary push names no
reporter. Cost: the
backend holds a push key and device tokens; and the push cannot fire when the
backend itself is down (D5). Alternatives (not chosen): overview only, with
alarms on Telegram (the recommendation); both Telegram and APNs.

### D4. How the phone reaches the backend

**Decided 2026-11-30: over the tailnet only, as recommended**, through the same
kind of door the owner's other services use. Off the tailnet the app and widget
show the last snapshot aged, a "cannot reach fleetpulse" banner, and the widget
becomes "unconfirmed" after 60 minutes (sections 9, 10, 11 E). Alert pushes
arrive without the tailnet. To confirm on a device in M4: that the widget
extension's traffic goes through the Tailscale VPN like the app's; if it does
not, this decision is reopened. Alternatives (not chosen): a public hostname
with the read token; the tailnet plus a public read-only relay of the snapshot.

### D5. Where the backend runs and what watches it

**Decided 2026-11-30 (changed from the recommendation): the backend runs on the
owner's production machine, the always-on node where his other deployed services
run. What watches it is "the app alone": no dead-man's switch, no hosted service,
no second watcher.** The dead-man's switch is removed from the design and the
milestones. **The remaining gap, stated plainly (section 13): a dead backend
sends no push and looks like "cannot reach fleetpulse" in the app and widget.**
The owner is told of the backend's own death only when he looks. Consequence
for the design: the assistant's sandbox VM is on a different machine and is
reachable only from the machine that hosts it, so its prober runs there as the
separate `fleetpulse-prober` and reports to the backend over the tailnet
(sections 4, 5.2, 7, 13). Alternatives (not chosen): a dead-man's switch on
another machine; a second fleet node probing `/healthz`; a self-hosted watcher.
An external watcher can be added later without changing the interface (v2).

### D6. Untrusted reporters

**Decided 2026-11-30: probe from outside** (the owner's words were "whichever
is lighter or more sensible", plus that he is less focused on trustworthiness
than on errors and reliability). The sandbox holds nothing, which the fleet's
rules require anyway. The prober decides the level from parsed fields and fixed
messages, with a size cap and a timeout, and that is the whole hostile-reporter
defence. Direction for the whole design: keep hostile-reporter defences
proportionate and simple, spend the effort on catching outages and errors. Cost:
a sandbox's internal state that is not visible from outside cannot be checked.
Alternatives (not chosen): a write-only token scoped to the sandbox's own
checks; both.

### D7. How a project declares its checks, and agents without network access

**Decided 2026-11-30: one central configuration file outside this repository,
as recommended.** The owner session edits it; the server validates it. A check
that is not declared cannot be reported, and a declared check that never
reports is `stale` from the first day. A project that has a real fact to publish
asks for it with `request file fleetpulse` in words. No agent gets network access
to the backend. Cost: every new check is an owner-session edit. Alternatives
(not chosen): declarations in each project's repository; reporters declaring
themselves on first report.

### D8. Data model

**Decided 2026-11-30: as in section 6, as recommended.** Four levels (`ok`,
`warning`, `failing`, `stale`); severity order failing, stale, warning, ok
(**stale above warning**); `fresh_for` per check, default three times its report
interval; history is all transitions for 90 days and the latest state; raw
reports are not kept. Alternatives (not chosen): stale below warning; a separate
`unknown` level; other history lengths; one fleet-wide `fresh_for`.

### D9. Who may write, who may read

**Decided 2026-11-30: simple tokens, as recommended** (section 12): a hashed
bearer token per heartbeat reporter (write, own checks only), a token per prober
scoped to explicit reporters, and one read-only token per device in the Keychain.
Alternatives (not chosen): the owner's identity provider for readers, as Parley
does; the tailnet identity alone; mutual TLS.

### D10. The widget

**Decided 2026-11-30: the full Home and Lock Screen set as in section 10.3**
(small, medium, large, and the three Lock Screen families), with these
decisions: stale is drawn in the danger palette with a clock symbol and the word
"Stale" (**no change to `scshafe-ios`**); the display becomes "unconfirmed" after
**60 minutes**; **a refresh button is added** (Medium and Large; an app intent,
which Apple documents as exempt from the budget); **no group filter in v1**.
The limits that drive the design are quoted in 10.1. Alternatives (not chosen):
a `stale` tone in `scshafe-ios`; unconfirmed after 30 minutes; a configurable
widget by group; fewer families.

### D11. Getting the app onto the phone

**Decided 2026-11-30 (changed from the recommendation): paid membership (the
owner has one), direct installs from his MacBook Air, no TestFlight for now.**
CI stays unsigned and never holds signing material. The Air has 8 GB of memory
and the owner wants the build tested there early, so **the first step of the app
milestone is an owner step with exact instructions**, which this project
prepares (M3, section 14). Cost: a direct install is renewed with the provisioning
profile rather than TestFlight's 90-day builds (how long a development profile lasts with a paid membership is to be confirmed in M4),
and a build on a device needs the Air. Alternatives (not chosen): paid with
TestFlight; a free Apple ID (rejected: 7-day expiry, no push).

### D12. The first reporters and milestones

**Decided 2026-11-30: as designed (section 15), with the Air build test added at
the start of the app milestone.** Reporters in order: the `fleetpulse`
self-reporter (M1); the assistant's sandbox VM, checked from outside by the
remote prober (M5); one real heartbeat reporter with a "does its job" fact; then
the rest one at a time. The app does not wait for M5: M3 and M4 run against the
dev-mode server's made-up reporters. Alternatives (not chosen): a real heartbeat
reporter first; the app first on fixtures only; a thinner v1.

## Owner steps (what the project will ask for, in order)

Nothing blocks the server work (M1, M2). Then:

- **M3, first:** build the app project on the MacBook Air following the
  instructions the project provides, and report the result and time.
- **M4:** a signed build on the phone (bundle ids, app group, signing).
- **M5:** the door, tokens and the central configuration file; the APNs key
  (placed as a secret file, with its key id and team id); the lane for
  `dev.toml [deploy]` and the runner it needs; installing the remote prober and
  its token on the machine that hosts the sandbox; and what the sandbox exposes
  to be probed.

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
