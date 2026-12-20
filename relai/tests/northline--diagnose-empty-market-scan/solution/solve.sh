#!/bin/bash
set -euo pipefail
cd /app
git apply --whitespace=nowarn "$(dirname "$0")/fix.patch"
