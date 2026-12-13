# Install contract

This page is the boundary between `diy-inference` and its clients. A client
installer may call the installer below only when it follows these rules.

## Ownership

`diy-inference` is a host service, not a child of diy-key or diy-port.

On Linux it runs as a root systemd service. On macOS it runs as a per-user
LaunchAgent, because launchd user services cannot share a root state directory;
clients on macOS must run as the installing user. The Docker project is
host-level.

- The first client that needs shared inference installs or starts it.
- Later clients reuse the same service and endpoint.
- Removing one client never removes the service.
- Only the explicit `diy-inference` uninstall command removes it.

The service owns the detector process, the model library, conversion jobs and
the converter child. Clients own their device identity, Protect adoption and
their own reports. The daemon has no device identity and does not talk to a
Protect console.

## Fixed paths

| Purpose | Linux | macOS |
|---|---|---|
| Code and virtualenv | `/opt/diy-inference` | `~/.local/opt/diy-inference` |
| Configuration | `/etc/diy-inference` | `~/Library/Application Support/diy-inference` |
| State, models and jobs | `/var/lib/diy-inference` | `~/Library/Application Support/diy-inference` |
| Token file | `/etc/diy-inference/token` | `<state>/token` |
| systemd unit | `diy-inference.service` | |
| launchd job | | `com.hutchx86.diy-inference` |
| Docker project | `diy-inference-service` | |
| Docker network | `diy-inference` | |

The Docker project mounts one host state directory at `/state`. The model,
model library, conversion jobs and token live below it.

## Endpoint and discovery

The daemon defaults to `127.0.0.1:8090`. A non-loopback bind requires a token.
The Linux and macOS installers generate the token only for a non-loopback bind
or when `--token` is given. The Docker service always uses a token because the
container binds `0.0.0.0`; the host publish stays loopback by default.

`client.token()` reads `DIY_INFERENCE_TOKEN` and then
`DIY_INFERENCE_TOKEN_FILE`. A token is attached only to the configured URL, not
to an auto-discovered candidate.

Clients in auto mode try the configured remote URL first when one is set, then
these local candidates. The first healthy compatible service wins; a client's
implementation may order the local ones differently.

- `http://127.0.0.1:8090`
- `http://127.0.0.1:8091`
- `http://127.0.0.1:8092`
- `http://host.docker.internal:8090`
- `http://inference:8090`
- `http://inference:8091`
- `http://inference:8092`
- `http://diy-inference:8090`
- `http://diy-inference:8091`
- `http://diy-inference:8092`

A newly installed local instance uses 8092 so it never collides with the
diy-key web UI on 8091 or the diy-port web UI on 8090. Clients also probe 8090
and 8091 for an existing service.

The token is sent only to the configured URL. A Docker client on the
`diy-inference` network may reach the service by either network alias. A
bare-metal client on the same host uses loopback. A client on another host uses
the explicit remote URL and token.

## API and compatibility

`GET /health` is unauthenticated and returns:

```json
{
  "ok": true,
  "service": "diy-inference",
  "api": 1,
  "version": "0.1.0",
  "model": "/state/models/yolov9-s-320.onnx",
  "device": "CPUExecutionProvider",
  "converter": true
}
```

`api` is the compatibility number. A client accepts only the API version it
implements. This contract covers API 1.

diy-key and diy-port also accept the older key-bundled health record that has
no `service` or `api` field. That is a compatibility exception for the existing
`diykey.ai.modeld_http` service; the standalone daemon always advertises
`service: diy-inference` and `api: 1`.

`POST /infer` requires the bearer token when the service has one, accepts a raw
`rgb24` frame with `X-Frame-Width`, `X-Frame-Height` and
`X-Frame-Format: rgb24`, and returns:

```json
{"detections": [{"label": "person", "score": 0.9, "box": [1, 2, 3, 4]}]}
```

Boxes are `x1, y1, x2, y2` in the submitted frame.

## Client modes

The client installer contract is:

```text
--inference auto      # reuse a compatible service, install one if missing
--inference local     # keep the client's local detector; do not install
--inference remote=URL
```

`auto` checks `/health` first. If a compatible service exists, the client writes
the endpoint and token and does not install another one. If none exists, the
client installs the daemon with its own runtime and model path. If installation
or model loading fails, the client keeps its local detector and reports the
failure.

`local` never installs the daemon and never contacts one. `remote` never
installs; it requires a healthy URL and, when configured, a token.

The key and port installers implement these flags. Their environment variables
remain supported for existing installs: diy-key selects with
`DIYKEY_MODELD_MODE=auto|local|remote|off`; diy-port selects with
`AIPORT_DETECTOR` plus `AIPORT_MODELD_URL`.

## Installer behaviour

The Linux installer:

- requires root;
- requires `--model PATH` or `DIY_INFERENCE_MODEL` and copies the model into
  the state directory; a `.rknn` model also needs and copies its `.json` sidecar;
- accepts `--bind ADDR`, `--port PORT`, `--token VALUE`, `--device NAME`,
  `--no-start` and `--skip-converter`;
- creates the state, model-library and job directories;
- generates a token once for a non-loopback bind, or uses `--token`;
- installs the converter virtualenv unless `--skip-converter` is given and
  points `DIY_INFERENCE_RUN_JOB` at the installed runner;
- writes `/etc/diy-inference/env` mode 0600;
- installs and starts `diy-inference.service` unless `--no-start`;
- waits for `/health` to report `service: diy-inference` and `api: 1`;
- is safe to run again; it preserves device, accelerator and thread settings.

The macOS installer follows the same rules for the current user and writes a
launchd plist.

The Docker installer creates the host state directory and token, then runs the
separate `diy-inference-service` Compose project. It copies the model into the
host state directory and publishes only `127.0.0.1:8090` by default. The state
directory defaults to `/var/lib/diy-inference` for root and
`$XDG_STATE_HOME/diy-inference` otherwise. The `diy-inference` network is shared
with clients; the project name differs from the key's own inference stack.

## Uninstall

`deploy/linux/uninstall.sh`, `deploy/macos/uninstall.sh` and
`deploy/docker/uninstall.sh` stop and remove the service, unit or Compose
project. They do not remove the state directory unless `--purge` is given, and
refuse to purge `/`, an empty path or the home directory. A client uninstall
never calls them.

## Conversion

The inference service owns the converter. Conversion jobs and the model
library live under the daemon's state directory. A client queues a job by
writing the job folder it is configured to use; it must point at the same
directory the daemon sees.

The converter runs third-party exporter code as the daemon user. The service
removes its token variables from the child environment, but a same-user child
can still read files the daemon can read. Run the daemon on a host that does
not hold unrelated secrets.

Remote inference does not copy conversion jobs between hosts. Conversion is
only available when the daemon and the job directory are on the same host and
runtime.
