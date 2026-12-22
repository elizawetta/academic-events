#!/bin/sh
set -eu
PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$PROJECT_ROOT"
# Work around the Homebrew Python / system expat mismatch on this Mac.
if [ "$(uname -s)" = Darwin ] && [ -d /opt/homebrew/opt/expat/lib ]; then
    export DYLD_LIBRARY_PATH="/opt/homebrew/opt/expat/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
fi
case "${1:-help}" in
    db-start)
        if pg_ctl -D .local/postgres status >/dev/null 2>&1; then
            echo 'PostgreSQL is already running.'
        else
            pg_ctl -D .local/postgres -l .local/postgres.log -o "-h '' -k $PROJECT_ROOT/.local/socket -p 55432" start
        fi
        ;;
    db-stop) pg_ctl -D .local/postgres stop -m fast ;;
    run) exec .venv/bin/python manage.py runserver 127.0.0.1:8000 ;;
    manage) shift; exec .venv/bin/python manage.py "$@" ;;
    install) exec uv pip install --python .venv/bin/python -r requirements-dev.txt ;;
    *) echo 'Usage: sh scripts/local.sh {db-start|db-stop|run|manage <args>|install}' ;;
esac
