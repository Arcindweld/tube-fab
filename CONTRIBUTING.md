# Contributing

Thanks for helping.  Issues and pull requests are welcome.

* **Run the tests** before a pull request: `python -m pip install pytest && python -m pytest -q`.
  The engine (`TubeFab/tubefab_core`) is plain Python 3.9+ with no dependencies. Keep it that
  way: it has to run inside Fusion's Python and in the standalone app.
* **Engineering changes** (geometry, copes, bending, structural, rulebook numbers) need a test
  that checks the result against an independent calculation or the rulebook. Rule packs store
  numbers and section references only, with a confidence of `rulebook` or `partial`. Cite the
  edition and section, and do not paste rulebook text.
* **Drawings and reports** show inches and millimetres.
* **Fusion code** (`TubeFab/tubefab_fusion`): long work runs off the main thread, and the model
  is edited only on Fusion's main thread. Never call `adsk.doEvents()` inside a command's
  execute handler.
* By contributing you agree your contribution is licensed under the MIT License (see `LICENSE`).
