# diy-inference agent rules

The service owns the detector and converter. Clients must not load a second detector when this service is healthy.

- Build and test: `python -m unittest discover -s tests -v`.
- Keep the HTTP contract stable: `GET /health`, `POST /infer` with `X-Frame-*` headers.
- Never commit models, firmware, runtime jobs, state or credentials.
- The converter must be optional; a detector-only host must still serve `/infer`.
- Keep client code dependency-free unless a dependency is clearly justified.
- Match the surrounding style. Comments explain why, not what.
- No em dashes or en dash ranges.
