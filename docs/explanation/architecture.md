# Architecture

The daemon is one process with one detector. It exposes HTTP to clients and starts a converter child when `DIY_INFERENCE_CONVERT_PYTHON` is set.

Clients such as diy-key and diy-port use the daemon instead of loading their own detector. The daemon has no device identity, does not talk to a Protect console, and does not need the key's state directory.

The Linux and macOS installers install one service for the whole host. The Docker deployment is a separate Compose project with a fixed `diy-inference` network and shared model/job volumes. Removing a client stack must not remove this project.

The detector model and the converter's output are runtime data. They live outside this repository.
