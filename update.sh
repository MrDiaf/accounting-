#!/usr/bin/env bash
# Uppdaterar i ordningen: säkerhetskopia, Git, beroenden, migrering, kontroll.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
main() {    # hela filen läses in innan git pull kan byta ut den
    [ -x .venv/bin/python ] || { echo "Programmet är inte installerat. Kör ./install.sh först."; exit 1; }
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "Det finns lokala ändringar i programmappen. Uppdateringen avbröts."; exit 1
    fi
    before=$(git rev-parse HEAD)
    trap 'echo "Uppdateringen avbröts. Tidigare version: $before. Databaskopian ligger i mappen backups."' ERR
    .venv/bin/python -m accountant --backup
    git pull --ff-only
    ./install.sh    # den nyss hämtade versionen: beroenden, migrering, kontroll
    echo "Uppdateringen är klar."
}
main "$@"; exit
