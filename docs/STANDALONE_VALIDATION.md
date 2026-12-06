# Standalone LIAS validation, December 6, 2026

## Original algorithm checks

All 18 tests in `tests/test_lias.py` passed with Python 3.13.7 and NumPy 2.4.3.
They include historical signal/control migration parity, measured-input replay,
frozen-model parity, configuration and interface failure handling.

## Independent source-bundle checks

The source ZIP was extracted outside the repository. A new virtual environment
installed it through a normal wheel build, with no editable checkout or source
path injection. Python isolated mode confirmed imports came from that environment's
`site-packages`. The environment reused host-provided NumPy and setuptools;
dependency downloads and broader Python/platform compatibility were not tested.

All three example configurations loaded their local frozen models successfully.
Both observer and service examples ran. The simulated service verified a core
allocation change and completed 10 learning samples before resuming 1 s acquisition.
All 15 portable tests passed, including 300 synthetic RF vectors compared with
outputs from the original frozen inference implementation, file-hash verification,
and the service action/learning demonstration.

## Delivery and maintenance

`standalone/lias-0.1.0.zip` is the complete tracked delivery, containing the
payload under `lias-0.1.0/`. The expanded `standalone/lias/` folder is generated
and ignored to avoid duplicating maintained source in Git. Models are unchanged frozen exports.
The core's 12 Python files are copied byte-for-byte from `src/lias/`.
Regenerate after canonical source or template changes:

```bash
python tools/build_standalone.py --archive standalone/lias-0.1.0.zip
```

The standalone payload manifest excludes itself and records every other shipped
file. The repository release manifest separately records this delivery and builder.
No Linux perf/CAT hardware validation or new paper performance experiment was run.
Project license selection remains pending as documented in the existing release.
