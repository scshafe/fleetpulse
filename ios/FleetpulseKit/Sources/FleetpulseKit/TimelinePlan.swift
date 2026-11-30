import Foundation

/// One planned widget entry. The widget renders each at `date` without a reload,
/// which is what makes a widget that is not refreshed still age correctly
/// (docs/design.md 10.2).
public struct PlanEntry: Sendable, Equatable {
    public let date: Date
    /// Evaluate levels at this time. For an entry that covers a cluster of
    /// `freshUntil`s it is `minGap` after `date`, so a check is shown stale slightly
    /// early, never late.
    public let evaluateAt: Date
    /// The snapshot is too old to trust: show the display as unconfirmed.
    public let unconfirmed: Bool

    public init(date: Date, evaluateAt: Date, unconfirmed: Bool) {
        self.date = date
        self.evaluateAt = evaluateAt
        self.unconfirmed = unconfirmed
    }
}

public enum TimelinePlanner {
    /// The entries for one fetched snapshot:
    ///
    /// 1. now (checks that go stale within `minGap` are already shown stale);
    /// 2. one entry per cluster of later `freshUntil`s within `horizon`;
    /// 3. at `fetchedAt + unconfirmedAfter`, the unconfirmed entry.
    ///
    /// Entries are at least `minGap` apart (WidgetKit's floor is about five minutes).
    public static func plan(
        snapshot: Snapshot, now: Date, horizon: TimeInterval = 3600,
        minGap: TimeInterval = 300, unconfirmedAfter: TimeInterval = 3600
    ) -> [PlanEntry] {
        let unconfirmedAt = snapshot.fetchedAt.addingTimeInterval(unconfirmedAfter)
        let limit = min(now.addingTimeInterval(horizon), unconfirmedAt)
        let candidates = snapshot.overview.reporters
            .filter(\.enabled)
            .flatMap(\.checks)
            .compactMap(\.freshUntil)
            .filter { $0 > now && $0 < limit }
            .sorted()

        // 1. now, absorbing what goes stale within minGap
        let soon = now.addingTimeInterval(minGap)
        let firstEvaluate = (candidates.first.map { $0 <= soon } ?? false) ? soon : now
        var entries = [PlanEntry(date: now, evaluateAt: firstEvaluate, unconfirmed: false)]

        // 2. one entry per cluster after that
        var index = candidates.firstIndex { $0 > soon } ?? candidates.count
        while index < candidates.count {
            let start = candidates[index]
            let covered = start.addingTimeInterval(minGap)
            entries.append(PlanEntry(date: start, evaluateAt: covered, unconfirmed: false))
            index = candidates.firstIndex { $0 > covered } ?? candidates.count
        }

        // 3. unconfirmed: a separate entry if there is room, else the last one becomes it
        let last = entries[entries.count - 1]
        if unconfirmedAt > last.date.addingTimeInterval(minGap) {
            entries.append(PlanEntry(date: unconfirmedAt, evaluateAt: unconfirmedAt, unconfirmed: true))
        } else {
            entries[entries.count - 1] = PlanEntry(
                date: last.date, evaluateAt: max(last.evaluateAt, unconfirmedAt), unconfirmed: true)
        }
        return entries
    }
}
