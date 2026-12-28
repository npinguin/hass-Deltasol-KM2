#!/usr/bin/env bash
# Run one exact-artifact phase on the same isolated HA configuration directory.
# The existing workflow owns ordering, browser lifetime and artifact publication.
set -euo pipefail

phase="${1:?qualification phase required}"

# The isolated HA process is a runner envelope, not a functional latency
# assertion. Keep the actual scenario deadlines in qualify_ha.py and report
# timeout/OOM/process failures distinctly before removing the container.
run_ha_container() {
  local container="$1" budget="$2" config="$3" scenario="$4"
  local started=$SECONDS code=0 elapsed
  timeout --kill-after=15s "$budget" docker run --name "$container" \
    --user "$(id -u):$(id -g)" \
    --network host --entrypoint python3 \
    -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$config:/qualification" \
    -v "$GITHUB_WORKSPACE/tests/qualify_ha.py:/qualify.py:ro" \
    -v "${RPT_INPUT:-$RUNNER_TEMP/BXPLUS_2.08.zip}:/reference/BXPLUS_2.08.zip:ro" \
    -v "${VSF_INPUT:-$RUNNER_TEMP/vbus_specification.vsf}:/reference/vbus_specification.vsf:ro" \
    "$HA_IMAGE" /qualify.py /qualification "$scenario" || code=$?
  elapsed=$((SECONDS - started))
  if [[ "$code" != 0 ]]; then
    if [[ "$code" == 124 || ( "$code" == 137 && "$elapsed" -ge "$budget" ) ]]; then
      echo "::error::HA process deadline reached: $scenario elapsed=${elapsed}s budget=${budget}s exit=$code"
      docker logs --since 90s --tail 100 "$container" 2>&1 || true
    else
      echo "::error::HA process failed: $scenario elapsed=${elapsed}s budget=${budget}s exit=$code"
    fi
    docker inspect --format 'HA_CONTAINER_STATE status={{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}} error={{.State.Error}}' "$container" || true
  fi
  docker rm -f "$container" >/dev/null 2>&1 || true
  echo "HA_PROCESS_RESULT scenario=$scenario elapsed=${elapsed}s budget=${budget}s exit=$code"
  return "$code"
}
if [[ "$phase" == regression ]]; then
  # Each source module runs once in its own bounded interpreter. A stalled
  # test prints the actual case and Python stacks rather than consuming HA time.
  group="${2:?source regression group required}"
  case "$group" in
    discovery|parameters|contracts) ;;
    *) echo "::error::Unknown source regression group: $group"; exit 2 ;;
  esac
  export RPT_ARCHIVE="${RPT_ARCHIVE:-${RUNNER_TEMP:?runner temp required}/BXPLUS_2.08.zip}"
  test -f "$RPT_ARCHIVE"
  if [[ "$group" == discovery ]]; then
    export VBUS_SPECIFICATION="${VBUS_SPECIFICATION:-${RUNNER_TEMP:?runner temp required}/vbus_specification.vsf}"
    test -f "$VBUS_SPECIFICATION"
  fi
  status=0
  selected=0
  for path in tests/test_*.py; do
    case "${path##*/}" in
      test_discovery.py) owner=discovery ;;
      test_parameters.py) owner=parameters ;;
      *) owner=contracts ;;
    esac
    [[ "$owner" == "$group" ]] || continue
    selected=$((selected + 1))
    echo "::group::SOURCE_REGRESSION $path"
    started=$SECONDS
    code=0
    timeout --kill-after=5s 360s python -u - "$path" <<'PY' || code=$?
import faulthandler
import sys
import unittest
from pathlib import Path

path = Path(sys.argv[1])


class BoundedResult(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        # Re-arm for every case, including asynchronous test cleanup.
        faulthandler.dump_traceback_later(90, exit=True)
        print(f"SOURCE_CASE {test.id()}", flush=True)

    def stopTest(self, test):
        super().stopTest(test)
        # Also bound class/module teardown and the next setup.
        faulthandler.dump_traceback_later(90, exit=True)


faulthandler.enable()
faulthandler.dump_traceback_later(90, exit=True)
try:
    suite = unittest.defaultTestLoader.discover(str(path.parent), pattern=path.name)
    assert suite.countTestCases(), f"No tests discovered in {path}"
    result = unittest.TextTestRunner(
        verbosity=2, resultclass=BoundedResult, durations=10
    ).run(suite)
finally:
    faulthandler.cancel_dump_traceback_later()
sys.exit(not result.wasSuccessful())
PY
    echo "SOURCE_REGRESSION $path exit=$code elapsed=$((SECONDS - started))s"
    echo "::endgroup::"
    if [[ "$code" != 0 ]]; then
      echo "::error::Source regression $path failed (exit $code); see last SOURCE_CASE and traceback."
      status=1
    fi
  done
  test "$selected" -gt 0
  exit "$status"
fi
if [[ "$phase" == developer-prepare || "$phase" == developer-run || "$phase" == developer-cleanup ]]; then
  Q="${RUNNER_TEMP:?runner temp required}/deltasol-developer-smoke"
  case "$phase" in
    developer-prepare)
      mkdir -p "$Q/config/custom_components"
      cp -a custom_components/deltasol "$Q/config/custom_components/"
      docker pull "$HA_IMAGE" || { sleep 2; docker pull "$HA_IMAGE"; }
      ;;
    developer-cleanup)
      bash "$0" browser-stop "$Q"
      for scenario in smoke smoke-browser smoke-restart smoke-restart-stored smoke-actions-stored smoke-recovery-stored smoke-archive-stored smoke-arrangement-stored smoke-monitoring-stored smoke-fallback-stored; do
        docker rm -f "deltasol-smoke-$scenario" >/dev/null 2>&1 || true
      done
      ;;
    developer-run)
      scenario="${2:?developer scenario required}"
      case "$scenario" in
        smoke|smoke-restart) budget=180 ;;
        smoke-browser) budget=270 ;;
        smoke-restart-stored) budget=360 ;;
        smoke-actions-stored) budget=240 ;;
        smoke-recovery-stored) budget=300 ;;
        # Three separately bounded 300s live archive journeys must preserve
        # one owner; envelope = those existing deadlines + process overhead.
        smoke-archive-stored) budget=990 ;;
        # Real stored archive continuation: distinct arrangement/priority
        # recovery/active shutdown. Retain the native 150/30/90s checks.
        smoke-arrangement-stored) budget=600 ;;
        # Active checkpoint recovery and registry work are distinct from source
        # fallback. Both retain their internal 100/120/60/90s bounds.
        smoke-monitoring-stored) budget=450 ;;
        smoke-fallback-stored) budget=540 ;;
        *) echo "::error::Unknown developer scenario: $scenario"; exit 2 ;;
      esac
      container="deltasol-smoke-$scenario"
      trap 'docker rm -f "$container" >/dev/null 2>&1 || true' EXIT
      started=$SECONDS
      echo "DEVELOPER_PHASE $scenario (limit ${budget}s)"
      run_ha_container "$container" "$budget" "$Q/config" "$scenario"
      echo "DEVELOPER_PHASE $scenario completed in $((SECONDS - started))s"
      ;;
  esac
  exit 0
fi
if [[ "$phase" == native-inputs ]]; then
  # Only the two inspected non-executable documentation files are excluded.
  # All runtime, tests, dependencies, workflows and metadata remain inputs.
  git ls-tree -r --full-tree "${2:-HEAD}" | \
    awk -F '\t' '$2 != "README.md" && $2 != "docs/RESOL_BX_PLUS_RESEARCH.md"' | \
    sha256sum | cut -d' ' -f1
  exit 0
fi
if [[ "$phase" == browser-start || "$phase" == browser-stop ]]; then
  Q="${2:?isolated browser directory required}"
  if [[ "$phase" == browser-stop ]]; then
    if [[ -f "$Q/chrome.pid" ]]; then
      kill "$(cat "$Q/chrome.pid")" 2>/dev/null || true
      rm -f "$Q/chrome.pid"
    fi
    exit 0
  fi
  mkdir -p "$Q"
  # Both source and packaged HA journeys use the same disposable Chrome.
  "${RESOL_BROWSER:-google-chrome}" --headless --no-sandbox --disable-dev-shm-usage \
    --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 \
    --user-data-dir="$Q/chrome" about:blank </dev/null >"$Q/chrome.log" 2>&1 &
  CHROME_PID=$!
  echo "$CHROME_PID" > "$Q/chrome.pid"
  for attempt in $(seq 1 60); do
    if curl --fail --silent --max-time 2 \
      http://127.0.0.1:9222/json/version >/dev/null; then
      echo "QUALIFICATION_BROWSER CDP ready after $attempt attempts"
      exit 0
    fi
    if ! kill -0 "$CHROME_PID" 2>/dev/null; then
      break
    fi
    sleep 1
  done
  echo "::error::Chromium CDP startup failed"
  tail -100 "$Q/chrome.log"
  exit 1
fi
Q="${RUNNER_TEMP:?runner temp required}/deltasol-qualification"
if [[ "$phase" == prepare || "$phase" == verify-inputs ]]; then
  # Each independent runner verifies the same assembled candidate and the
  # immutable predecessor selected by the repository's existing input pin.
  (cd "$Q" && sha256sum -c inputs.sha256)
  test "$(cat "$Q/source-tree")" = "$(git rev-parse HEAD^{tree})"
  python tests/verify_qualified_package.py "$Q/deltasol.zip"
  ROLLBACK_DIGEST=$(python -c 'import json; print(json.load(open("tests/qualification-inputs.json"))["rollback_sha256"])')
  echo "$ROLLBACK_DIGEST  $Q/rollback/deltasol.zip" | sha256sum -c -
  if [[ "$phase" == prepare ]]; then
    # The vendor archive is acquired independently on each runner, never
    # published or transferred as a CI artifact.
    curl --fail --location --retry 2 --connect-timeout 10 --max-time 60 \
      https://www.mastersolar.rs/wp-content/uploads/2021/02/BXPLUS_2.08.zip -o "$Q/BXPLUS_2.08.zip"
    echo "1bcc59cac3d4176c68de255fced3b95840bada06db33b0bdae0cddb007a9f079  $Q/BXPLUS_2.08.zip" | sha256sum -c -
    curl --fail --location --retry 1 --connect-timeout 10 --max-time 30 \
      https://raw.githubusercontent.com/danielwippermann/resol-vbus/ca988669c4bdb4f264f1432075523e77c6740d84/src/vbus_specification.vsf -o "$Q/vbus_specification.vsf"
    echo "5895a28248adc88c099a562d2754f61c0dac5c3106f3cfc53c76351b367a8cbe  $Q/vbus_specification.vsf" | sha256sum -c -
    docker pull "$HA_IMAGE" || { sleep 2; docker pull "$HA_IMAGE"; }
  fi
  exit 0
fi
verify_installed_package() {
  python - "$1" "$2" <<'PY'
import sys
from pathlib import Path
from zipfile import ZipFile

package, installed = map(Path, sys.argv[1:])
with ZipFile(package) as archive:
    expected = {row.filename for row in archive.infolist() if not row.is_dir()}
    actual = {
        str(path.relative_to(installed))
        for path in installed.rglob("*")
        if path.is_file()
    }
    assert actual == expected, (actual - expected, expected - actual)
    for name in expected:
        assert (installed / name).read_bytes() == archive.read(name), name
PY
}
if [[ "$phase" == communication ]]; then
  container="deltasol-qualification-communication"
  trap 'docker rm -f "$container" >/dev/null 2>&1 || true' EXIT
  for scenario in smoke-restoration-prepare smoke-restoration-stored smoke-communication-prepare smoke-communication; do
    case "$scenario" in
      smoke-restoration-*) P="$Q/restoration" ;;
      *) P="$Q/communication" ;;
    esac
    config="$P/custom_components/deltasol"
    if [[ "$scenario" == *-prepare ]]; then
      test ! -e "$config"
      mkdir -p "$config"
      unzip -q "$Q/deltasol.zip" -d "$config"
    fi
    case "$scenario" in
      # Only TEST inventory preparation has an owner-authorized 600s allowance;
      # its 240s performance target and all other scenario limits remain intact.
      smoke-restoration-prepare) budget=360 ;;
      smoke-communication) budget=900 ;;
      *) budget=180 ;;
    esac
    echo "QUALIFICATION_COMMUNICATION $scenario (limit ${budget}s)"
    started=$SECONDS
    verify_installed_package "$Q/deltasol.zip" "$config"
    RPT_INPUT="$Q/BXPLUS_2.08.zip" VSF_INPUT="$Q/vbus_specification.vsf" \
      run_ha_container "$container" "$budget" "$P" "$scenario"
    echo "QUALIFICATION_COMMUNICATION $scenario completed in $((SECONDS - started))s"
  done
  exit 0
fi
if [[ "$phase" == performance ]]; then
  variant="${2:?performance variant required}"
  scenario="${3:?performance scenario required}"
  case "$variant" in
    baseline) package="$Q/rollback/deltasol.zip" ;;
    candidate) package="$Q/deltasol.zip" ;;
    *) echo "::error::Unknown performance variant: $variant"; exit 2 ;;
  esac
  P="$Q/performance/$variant"
  config="$P/custom_components/deltasol"
  case "$scenario" in
    cold)
      # The inner TEST inventory limit is 600s; retain 60s for HA setup and
      # post-inventory evidence without changing that functional boundary.
      budget=660
      test ! -e "$config"
      mkdir -p "$config"
      unzip -q "$package" -d "$config"
      if [[ "$variant" == candidate ]]; then
        jq '.cadence.ids' "$Q/performance/baseline/performance-restored.json" > "$P/performance-cohort.json"
      fi
      ;;
    restored) budget=540 ;;
    *) echo "::error::Unknown performance scenario: $scenario"; exit 2 ;;
  esac
  verify_installed_package "$package" "$config"
  container="deltasol-qualification-performance-$variant-$scenario"
  trap 'docker rm -f "$container" >/dev/null 2>&1 || true' EXIT
  started=$SECONDS
  echo "QUALIFICATION_PERFORMANCE_PHASE $variant/$scenario (limit ${budget}s)"
  RPT_INPUT="$Q/BXPLUS_2.08.zip" VSF_INPUT="$Q/vbus_specification.vsf" \
    run_ha_container "$container" "$budget" "$P" "smoke-performance-$scenario"
  echo "QUALIFICATION_PERFORMANCE_PHASE $variant/$scenario completed in $((SECONDS - started))s"
  exit 0
fi
config="$Q/config/custom_components/deltasol"
phase_timeout=480
case "$phase" in
  baseline|rollback) package="$Q/rollback/deltasol.zip" ;;
  upgrade) package="$Q/deltasol.zip"; phase_timeout=660 ;;
  # Semantic lifecycle has real durable archive/role/peer boundaries, with
  # all original per-journey limits intact (including both 240s full scans).
  upgrade-native) package=""; phase_timeout=540 ;;
  upgrade-native-topology) package=""; phase_timeout=900 ;;
  upgrade-native-configuration) package=""; phase_timeout=720 ;;
  upgrade-native-operating) package=""; phase_timeout=900 ;;
  upgrade-native-weekly) package=""; phase_timeout=450 ;;
  # Separate uncertain write recovery from actual connection-mode testing;
  # likewise keep the three temperature recovery waits distinct from streaming.
  upgrade-recovery) package=""; phase_timeout=300 ;;
  upgrade-connection) package=""; phase_timeout=360 ;;
  upgrade-fallback) package=""; phase_timeout=540 ;;
  upgrade-passive) package=""; phase_timeout=300 ;;
  upgrade-priority-local) package=""; phase_timeout=360 ;;
  upgrade-priority-module) package=""; phase_timeout=420 ;;
  restart) package="" ;; # retain the candidate and its persisted state
  *) echo "::error::Unknown qualification phase: $phase"; exit 2 ;;
esac
if [[ -n "$package" ]]; then
  rm -rf "$config"
  mkdir -p "$config"
  unzip -q "$package" -d "$config"
fi
# A continuation must execute the exact assembled candidate, not files
# left over from another stage. The ZIP remains the sole source of truth.
if [[ -z "$package" ]]; then
  package="$Q/deltasol.zip"
fi
verify_installed_package "$package" "$config"
container="deltasol-qualification-$phase"
trap 'docker rm -f "$container" >/dev/null 2>&1 || true' EXIT
started=$SECONDS
echo "QUALIFICATION_PHASE $phase (limit ${phase_timeout}s)"
RPT_INPUT="$Q/BXPLUS_2.08.zip" VSF_INPUT="$Q/vbus_specification.vsf" \
  run_ha_container "$container" "$phase_timeout" "$Q/config" "$phase"
echo "QUALIFICATION_PHASE $phase completed in $((SECONDS - started))s"
