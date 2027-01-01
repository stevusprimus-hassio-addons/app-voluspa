#!/usr/bin/env bash
# Run in a Docker host with the two images already loaded. No live HA mounts.
set -euo pipefail
: "${HA_IMAGE:?Set HA_IMAGE to a Home Assistant Core image}"
: "${VOLUSPA_IMAGE:?Set VOLUSPA_IMAGE to a built Voluspa image}"
: "${VOLUSPA_TEST_IMAGE:?Set VOLUSPA_TEST_IMAGE to a PNG with one face}"
: "${AUTOMATION_YAML:?Set AUTOMATION_YAML to the generated test YAML}"
work=$(mktemp -d)
network=$(docker network create --internal "voluspa-test-$$")
media=$(docker volume create)
core=""
app=""
cleanup() {
  if [[ -n "$core" ]]; then docker rm -fv "$core" >/dev/null; fi
  if [[ -n "$app" ]]; then docker rm -fv "$app" >/dev/null; fi
  docker volume rm "$media" >/dev/null
  docker network rm "$network" >/dev/null
  rm -f "$work/options.json"
  rmdir "$work"
}
trap cleanup EXIT
echo '{"api_key":"smoke-test-not-a-real-credential","cameras":["camera.front"],"notification_images":true}' > "$work/options.json"
app=$(docker create -v "$media:/media" --network "$network" --network-alias local-voluspa \
  -e SUPERVISOR_TOKEN=smoke-supervisor -e VOLUSPA_DATA=/tmp "$VOLUSPA_IMAGE")
docker cp "$work/options.json" "$app:/tmp/options.json"
core=$(docker create -v "$media:/media" --network "$network" --network-alias supervisor \
  --entrypoint python "$HA_IMAGE" /smoke.py)
docker cp "$VOLUSPA_TEST_IMAGE" "$core:/fixture.png"
docker cp "$AUTOMATION_YAML" "$core:/automation.yaml"
docker cp scripts/automation-smoke.py "$core:/smoke.py"
docker start "$app" >/dev/null
# The isolated network has no Supervisor ingress proxy. Seed a saved profile
# in the disposable database before Core makes any requests.
docker exec "$app" python -c '
import json, time, urllib.request
from voluspa.sessions import Profile
import sqlite3
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:8787/ready", timeout=2).close()
        break
    except OSError:
        time.sleep(0.5)
else:
    raise RuntimeError("Voluspa did not start")
profile = Profile(profile="front", camera="camera.front")
with sqlite3.connect("/tmp/voluspa.db") as db:
    db.execute("INSERT INTO people(name,greeting_name,tags) VALUES(?,?,?)",
               ("Demo", "Alex", json.dumps(["Greet", "DoorOpen"])))
    db.execute("INSERT INTO profiles VALUES(?,?)", (profile.profile, profile.model_dump_json()))
'
if ! timeout 90 docker start -a "$core" || [[ $(docker inspect -f '{{.State.ExitCode}}' "$core") != 0 ]]; then
  docker logs "$app"
  exit 1
fi
