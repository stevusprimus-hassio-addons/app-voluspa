export type NotificationMode = "none" | "faces" | "unknown" | "errors";

export function automationYaml(
  host: string,
  camera: string,
  trigger: string,
  cooldown = 0,
  notify: NotificationMode = "none",
) {
  if (
    !/^[a-z0-9][a-z0-9-]*-voluspa$/.test(host) ||
    !/^camera\.[a-z0-9_]+$/.test(camera) ||
    !/^(binary_sensor|event|input_button)\.[a-z0-9_]+$/.test(trigger) ||
    !Number.isInteger(cooldown) ||
    cooldown < 0 ||
    cooldown > 3600
  )
    return "";

  const command = "voluspa_" + camera.slice(7);
  const transition = trigger.startsWith("binary_sensor.")
    ? `from: "off"
        to: "on"`
    : `not_to: ["unknown", "unavailable"]
    conditions:
      - condition: template
        value_template: >-
          {{ trigger.from_state is not none and trigger.from_state.state != 'unavailable'
             and trigger.to_state is not none
             and trigger.from_state.state != trigger.to_state.state }}`;
  const mode = cooldown
    ? `      - delay:
          seconds: ${cooldown}
    mode: single
    max_exceeded: silent`
    : "    mode: queued";

  const capture = `rest_command:
  ${command}:
    url: "http://${host}:8787/v1/recognize?camera=${camera}&request_id={{ request_id }}"
    method: POST
    headers:
      Authorization: !secret voluspa_authorization

automation:
  - alias: "Voluspa · ${trigger} → ${camera}"
    triggers:
      - trigger: state
        entity_id: ${trigger}
        ${transition}
    actions:
      - action: rest_command.${command}
        data:
          request_id: "{{ ('${camera}:' ~ trigger.entity_id ~ ':' ~ trigger.to_state.last_changed.isoformat()) | sha256 }}"
${mode}`;
  if (notify === "none") return capture;
  const condition = {
    faces: "trigger.event.data.faces | count > 0",
    unknown:
      "trigger.event.data.faces | selectattr('name', 'none') | list | count > 0",
    errors: "trigger.event.data.status == 'failed'",
  }[notify];
  const message =
    notify === "errors"
      ? "Recognition failed ({{ trigger.event.data.error }})."
      : notify === "unknown"
        ? "An unknown face was detected."
        : "Faces detected: {{ trigger.event.data.faces | count }}.";
  return (
    capture +
    `

  - alias: "Voluspa · ${camera} · ${notify}"
    triggers:
      - trigger: event
        event_type: voluspa_result
        event_data:
          source: ${camera}
    conditions:
      - condition: template
        value_template: "{{ ${condition} }}"
    actions:
      - action: persistent_notification.create
        data:
          notification_id: "voluspa_{{ trigger.event.data.event_id }}"
          title: "Voluspa · ${camera}"
          message: "${message}"
    mode: queued`
  );
}
