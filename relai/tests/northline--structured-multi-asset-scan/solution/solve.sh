#!/bin/bash
set -euo pipefail
cd /app
git apply --whitespace=nowarn "$(dirname "$0")/fix.patch"
git apply --whitespace=nowarn "$(dirname "$0")/test-updates.patch"
