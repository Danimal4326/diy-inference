# Local web console

The daemon serves a small console on the same address as the API, by default
`http://127.0.0.1:8090/`.

## Views

- **Overview**: requests, errors, average and last latency, CPU load, memory,
  the last few inference requests and the labels seen most often.
- **Activity**: the last 50 detector, face, embedding, plate and fusion
  requests with time, latency, labels or error.
- **Models**: loaded detector, Face and LPR availability, converter state and
  reason, and conversion jobs with progress, log tail, cancel and retry.
  Exporters can be started from the same view.
- **System**: model, device provider, converter state, bind address, PID,
  version, disk use, and restart/reboot controls.

The console does not select models. Models and conversion are chosen by the
client projects and by the model library; the daemon reports what it loaded
and lets the converter queue jobs.

## Controls

Writes carry the CSRF token embedded in the page. When the daemon has an API
token, the page prompts for it on the first control action and sends
`X-UI-Token`; the token is kept for the tab. The page also rejects an
unexpected `Host` header. The default bind is loopback.

- **Restart service** asks for confirmation, then exits the process. systemd,
  launchd or Compose starts it again. On a manual run it simply exits.
- **Reboot host** asks for confirmation and runs `systemctl reboot` on Linux.
  It is unavailable on macOS and in a container without systemd. Both buttons
  are disabled until `/api/status` confirms them and while a control request
  is in flight.

The console is not a remote administration surface. Keep the daemon on
loopback, or put TLS and authentication in front of it if it must be remote.

## Environment

- `DIY_INFERENCE_UI_HOSTS`: comma-separated extra hostnames allowed in the
  `Host` header.
- `DIY_INFERENCE_TOKEN`: protects `/infer`; when set, the console also needs it
  in `X-UI-Token` for control actions.
