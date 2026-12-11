"""Real-execution backend for the final-candidate diagnosis pilot (Kiko's engineering milestone).

This package is separate from the synthetic fixture in ``src/paired``. It reuses that package's
content-hash and JSONL conventions so Anik's analysis reads its records without changes.

Layout
------
``realpilot.inside``   code that runs INSIDE a worker sandbox. Standard library only. It never
                       imports the supervisor, the grader or anything outside its own directory.
``realpilot`` (rest)   trusted supervisor, custodian, ledger, grader and export code.
"""

VERSION = "0.1.0"
SCHEMA_VERSION = "1.1"
BACKEND = "realpilot/" + VERSION
