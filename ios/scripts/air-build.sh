#!/usr/bin/env bash
# Builds fleetpulse on this Mac and prints a report to paste back to the project
# (docs/air-build.md). Unsigned simulator build by default; `--device TEAMID`
# also does a signed build for a phone (needs your Apple ID in Xcode).
# Usage: ios/scripts/air-build.sh [--jobs N] [--device TEAMID]
set -uo pipefail
cd "$(dirname "$0")/../.."

JOBS=""
TEAM=""
while [ $# -gt 0 ]; do
  case "$1" in
    --jobs) JOBS="-jobs $2"; shift 2 ;;
    --device) TEAM="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

DERIVED="$(mktemp -d "${TMPDIR:-/tmp}/fleetpulse-air.XXXXXX")"
LOG="$DERIVED/log"
echo "== fleetpulse Air build report =="
echo "date:        $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "commit:      $(git rev-parse --short HEAD)"
echo "macOS:       $(sw_vers -productVersion) ($(uname -m))"
echo "memory (GB): $(( $(sysctl -n hw.memsize) / 1073741824 ))"
echo "disk free:   $(df -h / | awk 'NR==2 {print $4}')"
echo "swap before: $(sysctl -n vm.swapusage)"
xcodebuild -version 2>&1 | tr '\n' ' '; echo
command -v xcodegen >/dev/null || { echo "RESULT: xcodegen is not installed (see docs/air-build.md)"; exit 1; }
echo "xcodegen:    $(xcodegen --version 2>&1 | head -1)"

step() { # name, command...: runs it under /usr/bin/time -l, prints result, seconds and peak memory
  local name="$1"; shift
  local started=$SECONDS
  /usr/bin/time -l "$@" >"$LOG.$name" 2>"$LOG.$name.time"
  local status=$?
  local peak
  peak=$(awk '/maximum resident set size/ {printf "%d", $1/1048576}' "$LOG.$name.time")
  echo "step $name: exit $status, $((SECONDS - started)) s, peak memory of the largest process ${peak:-?} MB"
  if [ $status -ne 0 ]; then
    echo "--- last lines of $name ---"; tail -25 "$LOG.$name"; tail -5 "$LOG.$name.time"
  fi
  return $status
}

FAILED=0
step kit-tests swift test --package-path ios/FleetpulseKit || FAILED=1
step generate xcodegen generate --spec ios/project.yml || FAILED=1
if [ $FAILED -eq 0 ]; then
  # shellcheck disable=SC2086
  step simulator-build xcodebuild -project ios/Fleetpulse.xcodeproj -scheme Fleetpulse \
    -destination 'generic/platform=iOS Simulator' -derivedDataPath "$DERIVED/dd" \
    CODE_SIGNING_ALLOWED=NO $JOBS build || FAILED=1
fi
if [ $FAILED -eq 0 ] && [ -n "$TEAM" ]; then
  # shellcheck disable=SC2086
  step device-build xcodebuild -project ios/Fleetpulse.xcodeproj -scheme Fleetpulse \
    -destination 'generic/platform=iOS' -derivedDataPath "$DERIVED/dd-device" \
    -allowProvisioningUpdates DEVELOPMENT_TEAM="$TEAM" $JOBS build || FAILED=1
fi
echo "swap after:  $(sysctl -n vm.swapusage)"
echo "RESULT: $([ $FAILED -eq 0 ] && echo OK || echo FAILED)"
echo "(logs kept in $DERIVED)"
exit $FAILED
