// swift-tools-version: 6.2
// The logic the app and the widget share: the snapshot's types, how a snapshot
// ages on the phone, and how the widget's timeline is planned. No UI, no
// network: `swift test` runs it on a Mac without a simulator (docs/design.md 9, 10).
import PackageDescription

let package = Package(
    name: "FleetpulseKit",
    platforms: [.iOS(.v26), .macOS(.v26)],
    products: [.library(name: "FleetpulseKit", targets: ["FleetpulseKit"])],
    targets: [
        .target(name: "FleetpulseKit"),
        .testTarget(name: "FleetpulseKitTests", dependencies: ["FleetpulseKit"]),
    ],
    swiftLanguageModes: [.v6]
)
