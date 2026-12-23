#!/bin/sh
# Syntax-check the card file, then run its unit tests.
# Needs only Node (Debian's nodejs package); no npm packages.
set -e
cd "$(dirname "$0")/.."
node --check custom_components/migraine_barometer/www/migraine-barometer-cards.js
node --test tests/card/*.test.js
