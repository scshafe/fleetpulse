import Foundation
import Testing

@testable import FleetpulseKit

let t0 = Date(timeIntervalSince1970: 1_800_000_000)

func iso(_ date: Date?) -> String {
    guard let date else { return "null" }
    let formatter = ISO8601DateFormatter()
    return "\"\(formatter.string(from: date))\""
}

/// A check as the server sends it. Made-up names only.
func check(_ id: String, reported: String?, freshUntil: Date?, effective: String? = nil) -> String {
    let level = effective ?? reported ?? "stale"
    let rep = reported.map { "\"\($0)\"" } ?? "null"
    return """
    {"id":"\(id)","name":"\(id)","description":"d","level":"\(level)","level_reported":\(rep),
     "message":"m","received_at":\(iso(freshUntil.map { $0.addingTimeInterval(-600) })),
     "fresh_until":\(iso(freshUntil)),"since":\(iso(t0))}
    """
}

func overview(_ reporters: [String]) throws -> Overview {
    let json = """
    {"server_time":\(iso(t0)),"level":"ok","reporters":[\(reporters.joined(separator: ","))]}
    """
    return try Overview.decode(Data(json.utf8))
}

func reporter(_ id: String, enabled: Bool = true, group: String = "demo", checks: [String]) -> String {
    """
    {"id":"\(id)","name":"\(id)","group":"\(group)","enabled":\(enabled),
     "level":\(enabled ? "\"ok\"" : "null"),"checks":[\(checks.joined(separator: ","))]}
    """
}

@Suite struct DecodingTests {
    @Test func decodesTheServersSnapshot() throws {
        let o = try overview([reporter("demo-a", checks: [check("x", reported: "ok", freshUntil: t0.addingTimeInterval(600))])])
        #expect(o.serverTime == t0)
        let c = o.reporters[0].checks[0]
        #expect(c.levelReported == .ok)
        #expect(c.freshUntil == t0.addingTimeInterval(600))
    }

    @Test func aNeverReportedCheckDecodesWithNulls() throws {
        let o = try overview([reporter("demo-a", checks: [check("x", reported: nil, freshUntil: nil)])])
        let c = o.reporters[0].checks[0]
        #expect(c.levelReported == nil && c.receivedAt == nil && c.freshUntil == nil)
        #expect(c.level(at: t0) == .stale)
    }
}

@Suite struct AgingTests {
    @Test func aCheckIsBelievedUntilFreshUntilInclusive() throws {
        let until = t0.addingTimeInterval(600)
        let o = try overview([reporter("a", checks: [check("x", reported: "ok", freshUntil: until)])])
        let c = o.reporters[0].checks[0]
        #expect(c.level(at: until) == .ok)
        #expect(c.level(at: until.addingTimeInterval(0.001)) == .stale)
    }

    @Test func staleOutranksWarningAndFailingOutranksStale() {
        #expect(worstLevel([.ok, .warning, .stale]) == .stale)
        #expect(worstLevel([.warning, .failing, .stale]) == .failing)
        #expect(worstLevel([Level]()) == nil)
    }

    @Test func theFleetNeverReadsOkFromOldData() throws {
        let until = t0.addingTimeInterval(600)
        let o = try overview([reporter("a", checks: [check("x", reported: "ok", freshUntil: until)])])
        #expect(o.level(at: t0) == .ok)
        #expect(o.level(at: until.addingTimeInterval(1)) == .stale)
    }

    @Test func disabledReportersAreNotCountedAndNoReportersIsStale() throws {
        let o = try overview([reporter("a", enabled: false, checks: [check("x", reported: "failing", freshUntil: t0.addingTimeInterval(600))])])
        #expect(o.reporters[0].level(at: t0) == nil)
        #expect(o.level(at: t0) == .stale)
    }

    @Test func listsWorstFirst() throws {
        let fresh = t0.addingTimeInterval(600)
        let o = try overview([
            reporter("b-ok", checks: [check("x", reported: "ok", freshUntil: fresh)]),
            reporter("a-warn", checks: [check("x", reported: "warning", freshUntil: fresh)]),
            reporter("c-fail", checks: [check("x", reported: "failing", freshUntil: fresh)]),
            reporter("d-off", enabled: false, checks: [check("x", reported: "ok", freshUntil: fresh)]),
        ])
        #expect(o.ordered(at: t0).map(\.id) == ["c-fail", "a-warn", "b-ok", "d-off"])
    }

    @Test func aSnapshotIsUnconfirmedAfterTheLimit() throws {
        let s = Snapshot(overview: try overview([reporter("a", checks: [check("x", reported: "ok", freshUntil: t0.addingTimeInterval(9999))])]), fetchedAt: t0)
        #expect(s.isConfirmed(at: t0.addingTimeInterval(3600)))
        #expect(!s.isConfirmed(at: t0.addingTimeInterval(3601)))
        #expect(s.age(at: t0.addingTimeInterval(-5)) == 0)  // a clock behind the fetch is not a negative age
    }
}

@Suite struct TimelinePlanTests {
    func snapshot(_ untils: [TimeInterval]) throws -> Snapshot {
        let checks = untils.enumerated().map { check("c\($0.offset)", reported: "ok", freshUntil: t0.addingTimeInterval($0.element)) }
        return Snapshot(overview: try overview([reporter("a", checks: checks)]), fetchedAt: t0)
    }

    @Test func startsNowAndEndsUnconfirmedAtOneHour() throws {
        let plan = TimelinePlanner.plan(snapshot: try snapshot([]), now: t0)
        #expect(plan.first == PlanEntry(date: t0, evaluateAt: t0, unconfirmed: false))
        #expect(plan.last == PlanEntry(date: t0.addingTimeInterval(3600), evaluateAt: t0.addingTimeInterval(3600), unconfirmed: true))
        #expect(plan.count == 2)
    }

    @Test func eachFreshUntilWithinTheHourGetsAnEntryThatShowsItStale() throws {
        let untils: [TimeInterval] = [900, 1500, 2400]
        let s = try snapshot(untils)
        let plan = TimelinePlanner.plan(snapshot: s, now: t0)
        let checks = s.overview.reporters[0].checks
        for (check, offset) in zip(checks, untils) {
            let until = t0.addingTimeInterval(offset)
            // the first entry rendered at or after freshUntil must show it stale
            let entry = plan.first { $0.date >= until }!
            #expect(check.level(at: entry.evaluateAt) == .stale)
            // and the entry before it must not show it stale more than the early margin before
            let before = plan.last { $0.date < until }!
            #expect(check.level(at: before.evaluateAt) == .ok || before.evaluateAt >= until)
        }
    }

    @Test func entriesAreAtLeastFiveMinutesApart() throws {
        let plan = TimelinePlanner.plan(snapshot: try snapshot([60, 120, 310, 330, 900, 905, 1500, 3500]), now: t0)
        for (a, b) in zip(plan, plan.dropFirst()) {
            #expect(b.date.timeIntervalSince(a.date) >= 300)
        }
    }

    @Test func aCheckGoingStaleWithinFiveMinutesIsShownStaleAtOnce() throws {
        let s = try snapshot([120])
        let plan = TimelinePlanner.plan(snapshot: s, now: t0)
        #expect(s.overview.reporters[0].checks[0].level(at: plan[0].evaluateAt) == .stale)  // early, never late
    }

    @Test func checksBeyondTheHorizonOrAlreadyStaleAddNoEntries() throws {
        let plan = TimelinePlanner.plan(snapshot: try snapshot([9000, -10]), now: t0)
        #expect(plan.count == 2)
    }

    @Test func anOldSnapshotIsUnconfirmedAlready() throws {
        let s = Snapshot(overview: try snapshot([]).overview, fetchedAt: t0.addingTimeInterval(-4000))
        let plan = TimelinePlanner.plan(snapshot: s, now: t0)
        #expect(plan.count == 1 && plan[0].unconfirmed)
    }

    @Test func theUnconfirmedMomentCloseToTheLastEntryMergesIntoIt() throws {
        let plan = TimelinePlanner.plan(snapshot: try snapshot([3500]), now: t0)
        #expect(plan.last?.unconfirmed == true)
        for (a, b) in zip(plan, plan.dropFirst()) { #expect(b.date.timeIntervalSince(a.date) >= 300) }
    }
}
