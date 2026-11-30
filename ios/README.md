# ios

The app and its home-screen widget: every reporter's checks, how old each
status is, and what is failing or silent. Design: [docs/design.md](../docs/design.md)
(sections 9 and 10).

- `FleetpulseKit/`: the logic both targets share (the snapshot's types, how a
  snapshot ages on the phone, the widget's timeline plan). `swift test` runs it on a
  Mac without a simulator.
- `App/`, `Widget/`, `Shared/`: the app and the widget extension. Today a skeleton
  on made-up data; the real screens come after the Air build test.
- `project.yml`: the XcodeGen spec. The Xcode project is generated, not committed:
  `xcodegen generate --spec ios/project.yml`.
- `scripts/air-build.sh` and [docs/air-build.md](../docs/air-build.md): the build test
  on the MacBook Air (an owner step).

Built on `scshafe-ios` (Sui tokens and components, iOS 26 floor). CI builds it
unsigned on a hosted macOS runner; signing and installing are the owner's.
