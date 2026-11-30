import FleetpulseKit
import ScshafeTokens
import SwiftUI

/// How a level looks. Stale is drawn in the danger palette with a clock symbol and
/// the word "Stale" (D10): it is a problem, and it is not "failing" (we do not know).
extension Level {
    var tone: SuiTone {
        switch self {
        case .ok: .ok
        case .warning: .warn
        case .failing, .stale: .danger
        }
    }

    var symbolName: String {
        switch self {
        case .ok: "checkmark.circle.fill"
        case .warning: "exclamationmark.triangle.fill"
        case .failing: "xmark.octagon.fill"
        case .stale: "clock.badge.exclamationmark"
        }
    }

    var word: String {
        switch self {
        case .ok: "OK"
        case .warning: "Warning"
        case .failing: "Failing"
        case .stale: "Stale"
        }
    }
}
