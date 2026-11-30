import Foundation

/// One check as `GET /v1/overview` returns it (docs/design.md 8.2).
public struct CheckStatus: Codable, Sendable, Identifiable, Equatable {
    public let id: String
    public let name: String
    public let description: String
    /// The server's effective level at `serverTime`.
    public let level: Level
    public let levelReported: Level?
    public let message: String
    public let receivedAt: Date?
    public let freshUntil: Date?
    public let since: Date

    /// The level this check has at `now`, from `freshUntil`: what lets a snapshot
    /// age correctly on the phone without asking the server again. Never reported,
    /// or past `freshUntil`, is stale; exactly at `freshUntil` it is still believed
    /// (the server's rule).
    public func level(at now: Date) -> Level {
        guard let reported = levelReported, let until = freshUntil else { return .stale }
        return now > until ? .stale : reported
    }
}

public struct ReporterStatus: Codable, Sendable, Identifiable, Equatable {
    public let id: String
    public let name: String
    public let group: String
    public let enabled: Bool
    public let level: Level?
    public let checks: [CheckStatus]

    /// The worst of its checks at `now`; nil for a disabled reporter.
    public func level(at now: Date) -> Level? {
        enabled ? worstLevel(checks.map { $0.level(at: now) }) : nil
    }
}

public struct Overview: Codable, Sendable, Equatable {
    public let serverTime: Date
    public let level: Level
    public let reporters: [ReporterStatus]

    /// The fleet's level at `now`. No enabled reporter at all is stale, never ok.
    public func level(at now: Date) -> Level {
        worstLevel(reporters.compactMap { $0.level(at: now) }) ?? .stale
    }

    /// Reporters worst first, then by group and name, as the app lists them.
    public func ordered(at now: Date) -> [ReporterStatus] {
        reporters.sorted { a, b in
            let (la, lb) = (a.level(at: now)?.severity ?? -1, b.level(at: now)?.severity ?? -1)
            if la != lb { return la > lb }
            if a.group != b.group { return a.group < b.group }
            return a.name < b.name
        }
    }

    public static func decode(_ data: Data) throws -> Overview {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(Overview.self, from: data)
    }
}

/// An overview and when this phone fetched it. The app group's cache holds one.
public struct Snapshot: Codable, Sendable, Equatable {
    public let overview: Overview
    public let fetchedAt: Date

    public init(overview: Overview, fetchedAt: Date) {
        self.overview = overview
        self.fetchedAt = fetchedAt
    }

    public func age(at now: Date) -> TimeInterval { max(0, now.timeIntervalSince(fetchedAt)) }

    /// A snapshot nobody has refreshed for `limit` is unconfirmed: the display must
    /// not show plain ok from it (D10: 60 minutes on the widget).
    public func isConfirmed(at now: Date, limit: TimeInterval = 3600) -> Bool { age(at: now) <= limit }
}
