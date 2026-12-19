#!/usr/bin/env bash
# Local Firestore emulator for development, on localhost:8085.
# Data is exported to backend/.firestore-data when the emulator stops and imported on the
# next start, so students, actions and the Google connection survive restarts.
set -euo pipefail
cd "$(dirname "$0")/.."

DATA=.firestore-data
ARGS=(--host-port=localhost:8085 --export-on-exit="$DATA")
if ls "$DATA"/*overall_export_metadata >/dev/null 2>&1; then
  ARGS+=(--import-data="$DATA")
fi
exec gcloud emulators firestore start "${ARGS[@]}"
