# Dependency security baseline

Sandmann treats PDFs and their contents as untrusted input. The project requires
`pypdf>=7.2.0,<8.0`; older 6.x releases are not accepted because the
repository's Security workflow identified CVE-2026-150312 in pypdf 6.21.4,
with 7.2.0 listed as the fixed version.

`tests/test_dependency_security.py` guards the declared requirement against
an accidental downgrade or removal of the upper major-version bound.
The Security workflow additionally runs `pip-audit -r requirements.txt`
against the resolved dependency set.

This baseline does not authorize parsing arbitrary files outside Sandmann's
existing size, path, and sandbox restrictions. PDF content remains data only;
it is never executed or treated as trusted instructions.
