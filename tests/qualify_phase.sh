#!/usr/bin/env bash
# Run one exact-artifact phase on the same isolated HA configuration directory.
# The existing workflow owns ordering, browser lifetime and artifact publication.
set -euo pipefail

phase="${1:?qualification phase required}"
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
  google-chrome --headless --no-sandbox --disable-dev-shm-usage \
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
config="$Q/config/custom_components/deltasol"
phase_timeout=480
case "$phase" in
  baseline|rollback) package="$Q/rollback/deltasol.zip" ;;
  upgrade) package="$Q/deltasol.zip"; phase_timeout=1800 ;;
  restart) package="" ;; # retain the candidate and its persisted state
  *) echo "::error::Unknown qualification phase: $phase"; exit 2 ;;
esac
if [[ -n "$package" ]]; then
  rm -rf "$config"
  mkdir -p "$config"
  unzip -q "$package" -d "$config"
fi
container="deltasol-qualification-$phase"
trap 'docker rm -f "$container" >/dev/null 2>&1 || true' EXIT
started=$SECONDS
echo "QUALIFICATION_PHASE $phase (limit ${phase_timeout}s)"
timeout --kill-after=15s "$phase_timeout" docker run --rm --name "$container" \
  --network host --entrypoint python3 \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$Q/config:/qualification" \
  -v "$GITHUB_WORKSPACE/tests/qualify_ha.py:/qualify.py:ro" \
  -v "$Q/BXPLUS_2.08.zip:/reference/BXPLUS_2.08.zip:ro" \
  "$HA_IMAGE" /qualify.py /qualification "$phase"
echo "QUALIFICATION_PHASE $phase completed in $((SECONDS - started))s"
