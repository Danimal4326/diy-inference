# Architecture

The daemon is one process with one detector. It exposes HTTP to clients and starts a converter child when `DIY_INFERENCE_CONVERT_PYTHON` is set. The API version and health shape are fixed by the [install contract](../reference/install-contract.md).

Clients such as diy-key and diy-port use the daemon instead of loading their own detector. The daemon has no device identity, does not talk to a Protect console, and does not need the key's state directory.

The daemon also serves a local console and reports to an orchestrator through its own `diy-inference` project. The console and the orchestrator control loop share the same stats and control functions; neither reads model files or frames into the report.

The Linux installer installs a root systemd service; macOS installs a per-user LaunchAgent, so clients on macOS must run as the installing user. The Docker deployment is a separate `diy-inference-service` Compose project with a fixed `diy-inference` network and one host state mount. Removing a client stack must not remove this project.

The detector defaults to loopback and refuses a non-loopback bind without a token. The token is generated once by the installer and lives beside the state or under `/etc/diy-inference`.

The detector model and the converter's output are runtime data. They live outside this repository.
