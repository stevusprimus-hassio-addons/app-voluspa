# Voluspa roadmap

## First usable release

A doorbell automation requests one snapshot from a Home Assistant camera. Voluspa returns a result for each face and saves an annotated event. In Home Assistant, the operator opens that event, selects an unknown face, names and tags the person, then tests recognition with a different picture. The same flow accepts an uploaded still. Everything runs locally by default.

Start with a Supervisor app and an Ingress UI. Home Assistant automations can submit jobs and listen for results without installing a custom integration. Add an integration later if native actions, device diagnostics or entities justify maintaining a second package.

## Findings from the repositories

- [app-voluspa](https://github.com/stevusprimus-hassio-addons/app-voluspa) started with a README, MIT license and Python-oriented ignore file. Use a single app directory named `voluspa/` and keep CI at the repository root.
- [Double Take](https://github.com/stevusprimus/double-take#features) already documents detector adapters, training, REST, MQTT and Frigate. Preserve those workflows where useful. Treat its API, saved training data and MQTT topics as separate compatibility decisions. Start with one local recognition engine.
- [Edge](https://github.com/stevusprimus-hassio-addons/repository-edge/blob/main/.addons.yml) lists QuestDB and CodeProject.AI Server. Both use a target directory and architecture-specific GHCR images. Check the [shared deploy workflow](https://github.com/stevusprimus-hassio-addons/workflows/blob/main/.github/workflows/addon-deploy.yaml) before reuse. It sends an `addon` field. The [upstream workflow](https://github.com/hassio-addons/workflows/blob/main/.github/workflows/repository-updater.yaml) reads `app`. The [updater](https://github.com/hassio-addons/repository-updater#readme) still accepts the existing registry file and keys. Test dispatch explicitly to avoid an empty app selector.

## Delivery sequence

### 1. Prove recognition on target hardware

- Start on amd64 CPU. Evaluate a local detector, face alignment and embedding pipeline using OpenCV YuNet and SFace as candidates. Check model redistribution and use terms separately from library licenses. Pin accepted weights by checksum. Verify offline startup and aarch64 dependencies before advertising either architecture.
- Use consented, labeled pictures from the target cameras. Separate enrollment photos from test frames. Include visitors, similar faces, poor light, angles, empty scenes and groups. Measure false accepts, false rejects, p50/p95 latency, peak memory and disk per event on each target.
- Compare each face against references grouped by person. Record raw similarity and model version. Establish a documented 0–100 score mapping from validation data. A similarity percentage alone is not a probability. Reject weak or ambiguous matches as unknown, including near ties between different people.

**Exit test** — Record a reproducible benchmark, model license decision and threshold rationale. A known person and a visitor in one frame yield two independent results. If embedded inference is unsuitable, evaluate a local external adapter before committing to that dependency.

### 2. Build the app and one complete automation

Follow [Build a real app](https://contributors.home-assistant.io/apps/build-a-real-app/), [Ingress](https://contributors.home-assistant.io/apps/guides/ingress/) and [Core communication](https://contributors.home-assistant.io/apps/guides/communication/).

- Package a Python API, bounded inference worker and static frontend together. Put `config.yaml`, Dockerfile with pinned default `BUILD_FROM`, s6 service files, translations, documentation and artwork in `voluspa/`. Omit deprecated `build.yaml`. Validate options and expose readiness separately from model loading. Run without host networking or privileged mode.
- Serve the UI on internal port 8099 with Ingress enabled. Accept only the Supervisor ingress proxy at 172.30.32.2 on this listener. Use relative URLs, validate state-changing requests and test through the actual sidebar on desktop and mobile.
- Provide a separate authenticated internal API with no published host port. Document a Home Assistant `rest_command` using internal DNS and a rotatable app secret. Accept an allowlisted `camera.*` entity or JPEG/PNG bytes. Validate decoded size, format and orientation. Reject arbitrary URLs and filesystem paths.
- Fetch one camera frame via the Supervisor Core proxy. Enable `homeassistant_api: true` for camera access and result events. Keep the admin-capable Supervisor token server-side and out of logs. Limit requests, queue depth and processing time. Store accepted jobs durably and deduplicate by caller request ID.
- Return HTTP 202 and an event ID. Provide authenticated result lookup and emit `voluspa_result` on the Home Assistant event bus after saving the result. Include the caller ID so automations can correlate concurrent requests. Keep images and embeddings out of the bus. Document that Home Assistant and downstream consumers may retain their own copies of event metadata.

Proposed result for a 1280 × 720 image, with boxes measured in pixels from the top left after orientation correction. Values are illustrative.

```json
{
  "schema_version": 1,
  "event_id": "evt_42",
  "request_id": "doorbell_42",
  "source": "camera.front_door",
  "status": "completed",
  "duration_ms": 410,
  "image": {"width": 1280, "height": 720},
  "faces": [
    {"person_id": "p_7", "name": "Alex", "confidence": 92,
     "box": {"x": 100, "y": 120, "width": 84, "height": 98}},
    {"person_id": null, "name": null, "confidence": 14,
     "box": {"x": 580, "y": 90, "width": 75, "height": 92}}
  ]
}
```

**Exit test** — A real HA automation and a still upload both complete. No faces yields a successful empty array. A camera timeout yields a failed result with a reason. Duplicate triggers, unavailable Core, worker restart and queue saturation have documented recovery behavior. Include a working example automation in DOCS.md.

### 3. Manage people and references through Ingress

- Store people with stable IDs, editable names, many tags and multiple reference images. Keep SQLite records, migrations, model-versioned embeddings and private files under `/data`. Rebuild embeddings from references when the model changes.
- Support batch uploads with individual feedback for duplicates, blurry faces or missing faces. Require explicit selection for group photos. Allow removing one photo, editing tags and deleting a person with their references and embeddings. Invalidate cached matches immediately.
- Add an event detail view with selectable faces. Preview the selected crop before adding it to an existing person or creating a named, tagged person. Save an independent reference so event expiry cannot remove it. Never enroll automatically.

**Exit test** — Enroll two photos, restart, recognize a held-out photo, promote one unknown from a group, expire its event and recognize that person again. Removing the last reference disables matching for that identity.

### 4. Review events and control retention

- Provide a paginated timeline filtered by date, camera, person, tag and unknown status. Save the original once and render overlays from stored boxes. Offer an overlay toggle and keep labels readable at image boundaries.
- Display name or Unknown and the best identity score on every box. With no references show Unknown and an unavailable score in neutral gray. Keep detection confidence separate. Use the same displayed, rounded score for color selection.

| Default score | Box and label |
| --- | --- |
| 0–20 inclusive | Red |
| Above 20 and below 80 | Orange |
| 80–100 inclusive | Green |

- Make both boundaries and all three colors editable. Validate 0 ≤ low < high ≤ 100. Keep identity acceptance independent of display colors. A rejected candidate never exposes a guessed name. Preserve historical decisions when settings change.
- Propose seven days of event history, adjustable by age and storage budget. Sweep on startup and periodically, oldest first. Remove expired images, crops, thumbnail caches and records together with retry after interruptions. Protect references. Surface storage pressure and stop accepting new captures if space cannot be reclaimed.
- Allow immediate event deletion. On person deletion offer to purge linked events, warning when that removes group photos. Explain backup retention and the limits of deleting already exported data. Avoid logging identifying payloads.

**Exit test** — Check 19, 20, 21, 79, 80 and 81 plus custom boundaries, invalid settings, rotated pictures and overlapping faces. Test expiry across restarts, disk exhaustion, deletion and backup restore.

### 5. Register and verify Edge

Run a packaging and updater dry run during step 2. Publish after the preceding tests pass. Add this entry under `addons` in [repository-edge/.addons.yml](https://github.com/stevusprimus-hassio-addons/repository-edge/blob/main/.addons.yml) when the source target and matching images exist.

```yaml
  voluspa:
    repository: stevusprimus-hassio-addons/app-voluspa
    target: voluspa
    image: ghcr.io/stevusprimus-hassio-addons/voluspa/{arch}
```

1. Lint the manifest, Dockerfile and scripts. Run API, UI, migration and recognition tests. Verify shared tooling discovers the app without build.yaml. Adapt the app workflow if required.
2. Gate publication on successful main CI. Build and smoke-test each advertised architecture, publish public GHCR images tagged with the Edge version (`X.Y.Z-dev.N`) and labeled with the full source commit, and verify anonymous pulls.
3. Check DISPATCH_TOKEN and UPDATER_TOKEN permissions. Send one repository_dispatch of type `update` with `client_payload.app` set to `voluspa`. Test in isolation and inspect the generated diff for unintended changes to existing apps. Let the updater produce the listing.
4. Refresh the Edge store on a test HA OS instance. Install, open Ingress, execute the doorbell scenario, upgrade with existing references, then restore a pre-upgrade backup. Record tested versions and rollback instructions.

**Release criterion** — A fresh user can install from Edge, enroll, trigger, review and delete data using the published documentation.

## After the first release

Prioritize Frigate event deduplication and MQTT compatibility using real Double Take automation examples. Consider an import preview for labeled reference folders, with fresh embeddings. Add a native integration for a camera picker, action responses and diagnostic entities if needed. Keep object recognition and hardware accelerators behind separate benchmarks. Avoid using a face score alone to authorize physical access.
