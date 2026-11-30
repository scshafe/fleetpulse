import Foundation

/// A check's level. `stale` is never reported: it is concluded when nothing was
/// heard in time (docs/design.md section 6).
public enum Level: String, Codable, Sendable, CaseIterable, Comparable {
    case ok, warning, failing, stale

    /// Worst first: silence is a failure, so stale outranks warning (D8).
    public var severity: Int {
        switch self {
        case .ok: 0
        case .warning: 1
        case .stale: 2
        case .failing: 3
        }
    }

    public static func < (lhs: Level, rhs: Level) -> Bool { lhs.severity < rhs.severity }
}

public func worstLevel(_ levels: some Sequence<Level>) -> Level? { levels.max() }
