import FleetpulseKit
import Foundation

/// Made-up reporters, until the app talks to a server (M3) and the widget does (M4).
enum Fixture {
    static func snapshot(now: Date = .now) -> Snapshot {
        let iso = ISO8601DateFormatter()
        func time(_ offset: TimeInterval) -> String { "\"\(iso.string(from: now.addingTimeInterval(offset)))\"" }
        func check(_ id: String, _ level: String, effective: String? = nil, message: String, fresh: TimeInterval) -> String {
            """
            {"id":"\(id)","name":"\(id)","description":"made-up","level":"\(effective ?? level)","level_reported":"\(level)",
             "message":"\(message)","received_at":\(time(fresh - 600)),"fresh_until":\(time(fresh)),"since":\(time(-3000))}
            """
        }
        let json = """
        {"server_time":\(time(0)),"level":"failing","reporters":[
         {"id":"demo-mailer","name":"Demo mailer","group":"demo","enabled":true,"level":"failing","checks":[
           \(check("mail-checked", "failing", message: "last check 2 h ago", fresh: 1200)),
           \(check("backup-done", "ok", message: "fine", fresh: 900))]},
         {"id":"demo-site","name":"Demo site","group":"demo","enabled":true,"level":"ok","checks":[
           \(check("answers", "ok", message: "HTTP 200", fresh: 1800))]}]}
        """
        // Fixed, valid JSON: a failure here is a programming error caught by the build's tests.
        let overview = try! Overview.decode(Data(json.utf8))  // swiftlint:disable:this force_try
        return Snapshot(overview: overview, fetchedAt: now)
    }
}
