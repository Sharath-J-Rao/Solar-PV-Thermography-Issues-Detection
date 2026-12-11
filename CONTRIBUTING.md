# Contributing

1. Fork, branch from `main`, keep changes focused.
2. Install: `python -m pip install -e ".[test,raster,image,inference]"`.
3. Run `python -m compileall -q thermoai run_api.py run_training_worker.py` and `python -m pytest -q`.
4. Preserve the canonical 41-class taxonomy (`config/classes.json`); class names and indices must match across annotation, dataset, training and inference.
5. Add a release-notes / validation entry under `docs/` for user-visible changes and update `STATUS.md`.
6. Open a pull request using the template; CI and security checks must pass.
