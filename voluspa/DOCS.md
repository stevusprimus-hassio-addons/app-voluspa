# Voluspa developer preview

The API listens on port 8787 inside the Home Assistant network. No host port is published. Use a test instance and consented pictures.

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

## Open Web UI

Open Voluspa from Settings → Apps and select **Open Web UI**. Enable **Show in sidebar** for quick access. The panel accepts requests from Supervisor via Ingress. Keep the automation key separate.

- **People** supports multiple JPEG and PNG references per person. Select several files at once or add more in stages. Remove unwanted previews before saving. Use one clear face per picture. Successful uploads are kept if another file fails.
- **Tags** suggests existing labels as you type. Select a suggestion or use the arrow keys and Enter. Enter or comma adds a new chip. Remove chips with × or use Backspace on an empty field. Up to 30 tags are supported per person.
- **Analyze photos** submits one event per uploaded file. A configured camera can also supply one snapshot. **Events** supports name, tag, camera and date filtering. Open an event to see the original with optional boxes.
- **Review** shows events with unassigned faces. Select a face and save it under a new or existing name. The crop must contain exactly one detectable face. References survive event expiry. Manual assignments are displayed separately from the original automation result.
- **Settings** changes overlay colors and inclusive thresholds. Defaults are red through 20, orange between limits and green from 80. Gray means there is no reference score. Change retention and matching options in the app configuration.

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
- POST /v1/references?name=Alex accepts one raw JPEG or PNG with exactly one face. Repeat for more photos. Names currently group references. Use distinct names. Use People to edit names, tags and photos.
- POST /v1/recognize accepts raw JPEG or PNG bytes or a camera query parameter. Maximum 8 MiB and 12 megapixels. Use a unique request_id of 1–128 letters, digits or characters from `_.:-`. Reusing an ID while retained returns the existing event even if the input changes. HTTP 202 returns event_id and request_id. HTTP 429 means 16 jobs are pending.
- GET /v1/events/{event_id} returns queued, completed or failed. Boxes use oriented image pixels. A completed empty array means no faces. Unknown faces have a null name. Confidence is provisional, rounded nonnegative cosine similarity times 100, null without references. It is not a probability. The default minimum similarity is 0.5 and minimum lead over another person is 0.05.
- With Core connected, completed and failed results are posted as voluspa_result. Delivery retries with backoff while retained. Deduplicate by event_id. Camera capture occurs when the worker processes the job.
- SQLite stores original images and metadata unencrypted in /data/voluspa.db. Protect this directory and backups. Completed and failed events expire after retention_days (default 7) or sooner when storage_mb (default 512 MiB) requires oldest-first eviction. The budget counts event image bytes only. References, database overhead and backups are separate. Pending jobs survive restart. Cleanup runs on submission and every five minutes.

## Reading a comparison

Overview, Events and Review show the original face boxes and best score. Select a face in Event details to see every reference ranked by cosine similarity, including photos of the same person. For local SFace, similarity is shown as a percentage, not a probability. The card rounds to whole percentages and floors negative scores at zero. The list shows signed values to one decimal place.

The engine extracts one vector per reference. It does not retrain the model. The best photo determines each person's score. The leading person must meet the configured minimum and beat the next distinct person by the configured margin. A tie across people stays unknown. A second photo of the same person never counts as a competing identity.

From 0.2.1, the private breakdown records reference IDs, names, enrollment order, scores and matching thresholds until the event is removed. Deleting a reference removes its image but retains the historical score and name. The list is excluded from automation payloads. Older events show a fresh comparison with the current gallery when the original face box can be reproduced. This leaves the original event untouched.

## Optional Amazon Rekognition

The default provider is `local`. To opt in, go to **Settings → Apps → Voluspa → Configuration**. Enter credentials only in the app options. Keep them out of source control, screenshots and logs. Protect app backups. Cloud processing incurs AWS charges.

| Option | Value |
| --- | --- |
| provider | `local` or `aws` |
| aws_region | Choose before first use. Default `eu-central-1` (Frankfurt). |
| aws_collection_id | A new unique collection ID, for example `voluspa-home`. Leave blank to generate one automatically. |
| aws_access_key_id, aws_secret_access_key | Required for AWS. Use dedicated restricted credentials. |
| aws_session_token | Required only for temporary credentials. Replace them when they expire. |
| detection_threshold | Local YuNet minimum for triggered frames, default 0.85. Lowering it can increase false detections and uploads. |
| aws_threshold | Minimum AWS similarity in percent, default 99.0. |
| aws_margin | Required lead over the next distinct person in percentage points, default 2.0. |

Save and restart. **Enabling aws uploads crops from all saved reference photos**, including future additions. Voluspa creates a new collection using your ID or `voluspa-<uuid>` by default. Use 1–255 letters (A–Z, a–z), digits, underscores, dots or hyphens. The example IAM policy below requires the `voluspa-` prefix. If you choose a different prefix, adjust the policy accordingly. If the ID is already in use, choose a new ID. Once creation succeeds, leave the ID unchanged or blank to keep the same collection. It never imports an existing collection. Keep the same account, region and database. Do not share the collection with another installation, change it manually, or run two copies of a restored database. The local gallery is authoritative. Startup and gallery changes reconcile AWS entries, including deleting remote entries absent locally.

Check Voluspa → Settings for the collection and sync status. Wait for `synced` before testing. If AWS rejects a reference, open the affected profile in People and replace the marked photo. Sync errors block cloud matching. Network and SDK errors retry after five minutes. Restart after correcting configuration errors. Switching back to local disables network calls to AWS. This leaves the AWS collection in place. Local deletions sync when AWS is next enabled. If permanently retiring the app, remove its dedicated collection separately in AWS.

### Data flow

- YuNet checks each trigger locally. No detected face means no image upload. With an empty gallery there is no search. A missed detection cannot be recovered by AWS.
- Each detected face gets a separate JPEG with a small border. The crop may include surrounding details, especially in close-ups. The app does not attach source metadata, names, filenames or tags. For enrollment the only external image ID is the random reference UUID. Crops still contain biometric information. AWS receives image bytes and [stores face vectors in a collection](https://docs.aws.amazon.com/rekognition/latest/dg/collections.html).
- [SearchFacesByImage](https://docs.aws.amazon.com/rekognition/latest/APIReference/API_SearchFacesByImage.html) uses the largest face in a crop. Review crowded scenes carefully. Voluspa ranks returned scores locally using the same best-per-person rule. AWS similarity is normalized to 0–1 in `similarity` and shown on the 0–100 scale in `confidence`. The AWS defaults are starting values, not an assurance of identity. Check `status`, `provider` and the accepted name in automations. Do not unlock a door on a face match alone.
- AWS failures produce failed events without automatic SFace fallback. Historical detail views never trigger cloud searches. Requests still pending at restart use the provider active when processed. Wait for the queue to drain before changing providers.

### IAM policy example

Replace the account number and region. [AWS permissions reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonrekognition.html). After provisioning, remove the first statement and replace the wildcard collection name with the exact ID shown in Settings. No S3 access is required.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "rekognition:CreateCollection",
      "Resource": "*",
      "Condition": {"StringEquals": {"aws:RequestedRegion": "eu-central-1"}}
    },
    {
      "Effect": "Allow",
      "Action": [
        "rekognition:DescribeCollection",
        "rekognition:ListFaces",
        "rekognition:IndexFaces",
        "rekognition:DeleteFaces",
        "rekognition:SearchFacesByImage"
      ],
      "Resource": "arn:aws:rekognition:eu-central-1:123456789012:collection/voluspa-*"
    }
  ]
}
```

## Rebuild the AWS collection

In **Voluspa → Settings → AWS collection**, select **Rebuild AWS collection**. Check the collection ID, region and local reference count before selecting **Confirm rebuild**. Use this only for the collection dedicated to this installation. Every previous AWS face in it will be removed, even if it has no external ID. The collection ID, local photos, tags, profiles and event history stay the same. No extra IAM permissions are needed.

The app queues the job, pauses recognition and sends one freshly encoded crop per local reference with a new UUID. AWS charges may apply. It checks the complete remote inventory before switching the saved UUID mapping, removes the previous entries and verifies the final inventory. Settings shows progress and the last result until the app restarts. An empty local gallery, a changed reference list or an unverified collection blocks a rebuild.

If staging fails, Voluspa attempts to discard only this attempt’s uploads. After the UUID switch, it keeps the new mapping even if cleanup fails. Normal sync reconciles against the committed mapping on failure or restart. If unlinked entries still prevent synchronization, check the collection and retry the rebuild. Never share a collection between installations.
