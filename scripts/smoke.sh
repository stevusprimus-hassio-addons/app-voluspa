#!/usr/bin/env bash
set -euo pipefail

# Use disposable storage, local models and no Supervisor or cloud credentials.
id=$(docker run --detach --network none --tmpfs /data \
  -e VOLUSPA_API_KEY="$(openssl rand -hex 32)" "$1")
trap 'docker rm -f "$id" >/dev/null' EXIT
for _ in {1..60}; do
  if docker exec "$id" python -c '
import json, urllib.request
from pathlib import Path
assert Path("/opt/voluspa/ui/dist/index.html").is_file()
for path, status in [("health", "alive"), ("ready", "ready")]:
    with urllib.request.urlopen("http://127.0.0.1:8787/" + path, timeout=2) as response:
        assert json.load(response)["status"] == status
' 2>/dev/null; then
    echo "$1 ready offline"
    exit 0
  fi
  if [[ $(docker inspect -f '{{.State.Running}}' "$id") != true ]]; then break; fi
  sleep 1
done
docker logs "$id"
exit 1
