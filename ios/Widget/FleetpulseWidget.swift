import FleetpulseKit
import ScshafeTokens
import SwiftUI
import WidgetKit

/// The skeleton widget: the made-up snapshot, planned the way the real one will be
/// (docs/design.md 10.2): an entry now, one per upcoming freshUntil, and an
/// unconfirmed entry at one hour. M4 replaces the fixture with a fetch.
struct FleetEntry: TimelineEntry {
    let date: Date
    let plan: PlanEntry
    let snapshot: Snapshot
}

struct FleetProvider: TimelineProvider {
    func placeholder(in context: Context) -> FleetEntry { entry(now: .now) }

    func getSnapshot(in context: Context, completion: @escaping (FleetEntry) -> Void) {
        completion(entry(now: .now))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<FleetEntry>) -> Void) {
        let now = Date.now
        let snapshot = Fixture.snapshot(now: now)
        let entries = TimelinePlanner.plan(snapshot: snapshot, now: now).map {
            FleetEntry(date: $0.date, plan: $0, snapshot: snapshot)
        }
        completion(Timeline(entries: entries, policy: .after(now.addingTimeInterval(15 * 60))))
    }

    private func entry(now: Date) -> FleetEntry {
        let snapshot = Fixture.snapshot(now: now)
        let plan = TimelinePlanner.plan(snapshot: snapshot, now: now)[0]
        return FleetEntry(date: now, plan: plan, snapshot: snapshot)
    }
}

struct FleetWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: FleetEntry

    var body: some View {
        let level = entry.snapshot.overview.level(at: entry.plan.evaluateAt)
        let shown = entry.plan.unconfirmed ? Level.stale : level
        switch family {
        case .accessoryInline:
            Text("\(shown.word) · \(entry.snapshot.fetchedAt, style: .relative)")
        case .accessoryCircular:
            Image(systemName: shown.symbolName).font(.title2)
        default:
            VStack(alignment: .leading, spacing: 4) {
                Label(entry.plan.unconfirmed ? "Unconfirmed" : shown.word, systemImage: shown.symbolName)
                    .foregroundStyle(shown.tone.text)
                Text("fetched \(entry.snapshot.fetchedAt, style: .relative) ago").font(.caption)
            }
        }
    }
}

struct FleetpulseWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "dev.fleetpulse.overview", provider: FleetProvider()) { entry in
            FleetWidgetView(entry: entry)
                .containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("fleetpulse")
        .description("Whether everything is doing its job, and how old that is.")
        .supportedFamilies([
            .systemSmall, .systemMedium, .systemLarge,
            .accessoryCircular, .accessoryRectangular, .accessoryInline,
        ])
    }
}

@main
struct FleetpulseWidgetBundle: WidgetBundle {
    var body: some Widget { FleetpulseWidget() }
}
