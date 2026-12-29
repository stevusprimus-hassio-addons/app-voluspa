# Voluspa developer preview

The API listens on port 8787 inside the Home Assistant network. No host port is published. This version has no Ingress interface yet. Use a test instance and consented pictures.

## Home Assistant

Set `api_key` to a random secret of at least 24 printable ASCII characters. Generate one with `openssl rand -hex 32`. Put only permitted camera entity IDs in `cameras`. Restart after changing options. Keep the Supervisor token private. The app uses it for the [Core proxy](https://contributors.home-assistant.io/apps/guides/communication/), which grants administrative access.

Store the full value `Bearer YOUR_KEY` as `voluspa_authorization` in Home Assistant's secrets.yaml. Replace local-voluspa with the installed app ID with underscores converted to hyphens. Replace both entity IDs with your own. The following example belongs in configuration.yaml, merged with any existing sections.

```yaml
rest_command:
  voluspa_door:
    url: "http://local-voluspa:8787/v1/recognize?camera=camera.front_door&request_id={{ request_id }}"
    method: POST
    headers:
      Authorization: !secret voluspa_authorization

automation:
  - alias: Recognize doorbell snapshot
    triggers:
      - trigger: state
        entity_id: binary_sensor.doorbell
        to: "on"
    actions:
      - action: rest_command.voluspa_door
        data:
          request_id: "{{ trigger.to_state.context.id }}"
  - alias: Report Voluspa results
    triggers:
      - trigger: event
        event_type: voluspa_result
        event_data:
          source: camera.front_door
    actions:
      - action: persistent_notification.create
        data:
          notification_id: "voluspa_{{ trigger.event.data.event_id }}"
          message: >-
            {{ trigger.event.data.status }}.
            {{ trigger.event.data.faces | count }} faces detected.
```

The example creates notifications outside Voluspa's retention policy. Home Assistant may also record event payloads including names.

## Local development

After the setup in the repository README, run from the project root in an activated virtual environment. Use a single worker. Run curl from another shell with the same API key.

```sh
export VOLUSPA_DATA="$PWD/local/data"
export VOLUSPA_API_KEY="$(openssl rand -hex 32)"
python -m uvicorn voluspa.api:create_app --factory --port 8787 --no-access-log
```

For Docker, build with `docker build -t voluspa:dev voluspa` and start with `docker run --rm -p 127.0.0.1:8787:8787 -e VOLUSPA_API_KEY -v voluspa-data:/data voluspa:dev`. Local mode works without Core for uploads and polling.

```sh
base=http://127.0.0.1:8787
auth="Authorization: Bearer $VOLUSPA_API_KEY"
curl -fsS "$base/ready"
curl -fsS -H "$auth" --data-binary @local/people/Alex/front.jpg "$base/v1/references?name=Alex"
curl -fsS -H "$auth" --data-binary @local/probes/door.jpg "$base/v1/recognize?request_id=door-1"
curl -fsS -H "$auth" "$base/v1/events/REPLACE_WITH_EVENT_ID"
```

## API behavior

- GET /health checks worker liveness. GET /ready requires the models and reference gallery. All /v1 routes require the app bearer key.
- POST /v1/references?name=Alex accepts one raw JPEG or PNG with exactly one face. Repeat for more photos. Names currently group references. Use distinct names. Individual reference deletion and tags are pending.
- POST /v1/recognize accepts raw JPEG or PNG bytes or a camera query parameter. Maximum 8 MiB and 12 megapixels. Use a unique request_id of 1–128 letters, digits or characters from `_.:-`. Reusing an ID while retained returns the existing event even if the input changes. HTTP 202 returns event_id and request_id. HTTP 429 means 16 jobs are pending.
- GET /v1/events/{event_id} returns queued, completed or failed. Boxes use oriented image pixels. A completed empty array means no faces. Unknown faces have a null name. Confidence is provisional, rounded nonnegative cosine similarity times 100, null without references. It is not a probability. The default minimum similarity is 0.5 and minimum lead over another person is 0.05.
- With Core connected, completed and failed results are posted as voluspa_result. Delivery retries with backoff while retained. Deduplicate by event_id. Camera capture occurs when the worker processes the job.
- SQLite stores original images and metadata unencrypted in /data/voluspa.db. Protect this directory and backups. Completed and failed events expire after retention_days (default 7) or sooner when storage_mb (default 512 MiB) requires oldest-first eviction. The budget counts event image bytes only. References, database overhead and backups are separate. Pending jobs survive restart. Cleanup runs on submission and every five minutes.
