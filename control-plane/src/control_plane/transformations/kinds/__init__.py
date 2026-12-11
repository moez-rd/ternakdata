"""The kinds of transformation: one module per kind, listed in registry.py. A kind says
what its settings and run requests are, which runner runs it, and builds that runner's
spec (the runner owns the spec; tests check this copy against the schema it exports)."""
