# Independent LIAS delivery

Download or copy [lias-0.1.0.zip](lias-0.1.0.zip), extract it to a separate
directory, and follow the included `README.md`. The ZIP includes the complete
algorithm, three frozen models, configurations, examples, tests and provenance.
It does not depend on the rest of the research repository.

Only `src/lias/` is maintained as algorithm source in Git. The expanded delivery
folder is generated and ignored rather than tracked as a second implementation.
To rebuild both the expanded folder and ZIP from the repository root:

```bash
python tools/build_standalone.py --archive standalone/lias-0.1.0.zip
```

The generated folder is `standalone/lias/`. Read its `README.md`, install it with
`python -m pip install .` from that folder, then run its examples and tests.
Installation requires Python 3.11+, NumPy and setuptools. Models/examples are
source-bundle assets; keep the extracted folder after installing the library.

No hardware qualification or new paper measurements are implied. Project license
selection remains pending; see the bundled notice and repository known gaps.
