#!/usr/bin/env bash
# Run one exact-artifact phase on the same isolated HA configuration directory.
# The existing workflow owns ordering, browser lifetime and artifact publication.
set -euo pipefail

phase="${1:?qualification phase required}"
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
