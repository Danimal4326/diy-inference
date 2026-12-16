# Orchestrator reporting and control

diy-inference can report to a diy-orchestrator as its own `diy-inference`
project. It uses the same `diy.info/v1` schema as the device daemons.

## Configure

Set these variables in the service environment:

| Variable | Meaning |
| --- | --- |
| `DIYINFERENCE_ORCHESTRATOR_ENDPOINT` | Full report URL ending in `/api/v1/report` |
| `DIYINFERENCE_ORCHESTRATOR_KEY` | Report key with `report:write` |
| `DIYINFERENCE_ORCHESTRATOR_CONTROL_KEY` | Control key; enables the actions below |
| `DIYINFERENCE_ORCHESTRATOR_INTERVAL` | Report period in seconds, default 30 |
| `DIYINFERENCE_ORCHESTRATOR_COMMAND_WAIT` | Command long-poll wait in seconds, 1 to 25, default 25 |
| `DIYINFERENCE_ORCHESTRATOR_CA` | PEM CA bundle for a private orchestrator certificate |
| `DIYINFERENCE_ORCHESTRATOR_ALLOW_HTTP` | Set to 1 for a plain-HTTP test endpoint |
| `DIYINFERENCE_ORCHESTRATOR_COMMANDS_ENDPOINT` | Override the derived commands URL |

The old `DIY_ORCHESTRATOR_*` names still work with a one-time warning.

Create a `diy-inference` project in the orchestrator (manual/import is enough),
then copy its report and control keys into the service environment and restart
the daemon. The orchestrator learning the first report creates the project view.

## Actions

With a control key, the daemon advertises:

- `inference.restart`: restart the process; the service manager or Compose
  starts it again.
- `inference.reboot`: reboot the Linux host. The orchestrator action requires
  the `confirm` field to be exactly `reboot`.

The daemon persists the command ID and terminal result before it exits or
restarts. A redelivered command posts the stored result instead of running the
action again. The reboot path queues `systemctl --no-block reboot`, then posts
the result; if the host goes down first, the redelivery still finds the stored
result.

## Report contents

The report carries request count, errors, average and last inference latency,
CPU load, memory and storage, the model, the device provider and converter
state. It does not include frame pixels or model files.
