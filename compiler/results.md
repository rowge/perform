# Measured results

These counts come from a run of this compiler. `PLAN.md` points here. This file changes when a measurement is taken.

Saved output, `python3 compiler/compose_check.py --golden`: compared 209, same 128, intended 81, regressions 0, lost 0.

That run printed `tree eb694696e7f4869003cf5252170767f9aed785ec uncommitted changes`. The uncommitted work is the stopped-block fix and the `fer-other` intended record. A stopped in-order block keeps nothing when the step that stopped it produced nothing. `at-once-order-reject-write-json-compare-long` matches the saved run: exit 1, an empty screen, and `no` on the error screen. `fer-other` is recorded under intended. A command that does not start keeps no earlier command status, so that page takes the fail path.

The sweep and the stored runs were not measured again for this check.
