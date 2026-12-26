#!/bin/sh
# Use no bot token, database or live webhook in this test.
set -eu
probe() {
  curl --silent --show-error --fail --retry 15 --retry-connrefused --retry-delay 1 http://127.0.0.1:18235/health
  test "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:18235/webhook)" = 403
}
if [ "$1" = native ]; then
  PORT=18235 BOT_TOKEN='' WEBHOOK_SECRET_TOKEN=fixture gunicorn bot:app &
  pid=$!
  trap 'kill "$pid" 2>/dev/null || true' EXIT
  probe
  kill -TERM "$pid"
  wait "$pid"
  trap - EXIT
else
  shift
  docker run -d --name postbot-python-test -e WEBHOOK_SECRET_TOKEN=fixture -e PORT=18235 \
    -p 127.0.0.1:18235:18235 postbot-python "$@"
  trap 'docker logs postbot-python-test && docker rm -f postbot-python-test' EXIT
  probe
  docker stop -t 40 postbot-python-test
  test "$(docker inspect -f '{{.State.ExitCode}}' postbot-python-test)" = 0
fi
