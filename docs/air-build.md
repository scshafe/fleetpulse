# Air build test (owner step)

The first thing in the app milestone (docs/design.md 14 and 15, D11): show that the
app and widget build on the MacBook Air (8 GB of memory) before any more app work.
This builds a skeleton: one screen and one widget on made-up data, the shared
`FleetpulseKit` logic, and the `scshafe-ios` package. Nothing in it is secret and
nothing real is shown.

It takes about 10 to 20 minutes the first time (it fetches packages). It changes
nothing outside a temporary folder and the cloned repository.

## 1. What the Mac needs (once)

- Xcode 26 or later from the App Store or developer.apple.com, opened once so it
  finishes installing its components. In a terminal: `sudo xcodebuild -license accept`
  (or accept it in the Xcode window) and `xcodebuild -runFirstLaunch`.
- The iOS 26 simulator runtime is not needed for this test (it builds for
  "generic" simulator). It is needed later to run tests.
- XcodeGen 2.46.0. With Homebrew: `brew install xcodegen`. Without it, the same
  pinned release CI uses:

  ```sh
  curl -sSfL -o /tmp/xcodegen.zip \
    https://github.com/yonaskolb/XcodeGen/releases/download/2.46.0/xcodegen.zip
  echo "4d9e34b62172d645eed6457cac13fc222569974098ef4ee9c3368bedf0196806  /tmp/xcodegen.zip" | shasum -a 256 -c -
  unzip -q /tmp/xcodegen.zip -d "$HOME/.local/xcodegen"
  export PATH="$HOME/.local/xcodegen/xcodegen/bin:$PATH"
  ```

  (Add the `export` line to your shell profile if you want to keep it.)
- About 10 GB of free disk space.

## 2. Run it

The repository is public; no login or token is needed.

```sh
git clone https://github.com/scshafe/fleetpulse.git
cd fleetpulse
ios/scripts/air-build.sh
```

Close other heavy apps first (browsers with many tabs, Docker, other Xcode
projects): the point is to see how the build does on this machine as it is used.
If memory pressure is high and the build is killed or the Mac stalls, run it again
with fewer parallel jobs and say that you did: `ios/scripts/air-build.sh --jobs 2`.

## 3. What it does

1. Runs the `FleetpulseKit` unit tests (`swift test`).
2. Generates the Xcode project from `ios/project.yml`.
3. Builds the app and the widget extension for the simulator, unsigned.
4. Prints a report: Mac model facts, Xcode version, each step's result, seconds and
   peak memory, and the swap in use before and after.

## 4. What to send back

Paste the whole report block (from `== fleetpulse Air build report ==` to
`RESULT:`) into the session. If a step fails, the report already includes the last
lines of its log. Also say whether the Mac was usable during the build, or whether
it swapped heavily or stalled.

## 5. Optional: a signed build for the phone

Only if you are ready to also try signing (this is M4's step, not required now):
sign in to Xcode with the Apple ID of the paid membership (Xcode, Settings,
Accounts), connect nothing, and run:

```sh
ios/scripts/air-build.sh --device <YOUR_TEAM_ID>
```

The team id is on developer.apple.com under Membership details. It is given on the
command line and is not stored in the repository. `-allowProvisioningUpdates` lets
Xcode create the App IDs (`com.scshafe.fleetpulse` and `com.scshafe.fleetpulse.widget`)
and the app group (`group.com.scshafe.fleetpulse`) on the first run. Installing on a
phone comes with M4.
