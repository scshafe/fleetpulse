import FleetpulseKit
import ScshafeComponents
import ScshafeTokens
import SwiftUI

/// The skeleton's one screen: the made-up snapshot, worst first, with the age.
/// The real overview, detail, settings and the not-reachable state come after the
/// Air build test (docs/design.md section 15, M3).
struct ContentView: View {
    let snapshot = Fixture.snapshot()

    var body: some View {
        let now = Date.now
        NavigationStack {
            List {
                Section {
                    HStack {
                        let level = snapshot.overview.level(at: now)
                        SuiChip(level.word, tone: level.tone, systemImage: level.symbolName)
                        Spacer()
                        Text("fetched \(snapshot.fetchedAt, style: .relative) ago")
                            .suiText(.caption)
                    }
                }
                ForEach(snapshot.overview.ordered(at: now)) { reporter in
                    Section(reporter.name) {
                        ForEach(reporter.checks) { check in
                            let level = check.level(at: now)
                            HStack {
                                SuiChip(level.word, tone: level.tone, systemImage: level.symbolName)
                                Text(check.name)
                            }
                        }
                    }
                }
            }
            .navigationTitle("fleetpulse")
        }
    }
}
