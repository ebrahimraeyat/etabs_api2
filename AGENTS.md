# etabs_api — Agent Guide

Python package that drives **CSI ETABS / SAFE / SAP2000** structural software via COM (`comtypes`). **Windows-only** — every integration path needs the CSI app installed and (usually) running. See [README.md](README.md) for the user-facing intro and install.

## Architecture

- The package lives under a `src/` layout: [src/etabs_api/](src/etabs_api/). The wheel packages only `src/etabs_api` (see [pyproject.toml](pyproject.toml)).
- [src/etabs_api/etabs_obj.py](src/etabs_api/etabs_obj.py) defines `EtabsModel`, the orchestrator. Its `__init__` opens the COM object as `self.SapModel` and attaches ~20 feature submodules as attributes.
- **Submodule pattern**: each feature is its own module/class, constructed with the parent and storing `self.etabs` + `self.SapModel`. Access features through the parent object, e.g. `etabs.database`, `etabs.area`, `etabs.frame_obj`, `etabs.load_patterns`, `etabs.results`, `etabs.design`, `etabs.points`, `etabs.story`. When adding a feature, follow this pattern and wire it up in `EtabsModel.__init__`.
- **Connection**: [src/etabs_api/find_etabs.py](src/etabs_api/find_etabs.py) → `find_etabs.find_etabs(...)` attaches to a running instance (or launches one). Inside `EtabsModel`, `attach_to_instance=True` is the default.

## Conventions

- Internal imports are **relative** (`from .area import Area`). Keep them relative within `etabs_api`.
- `snake_case` for methods/functions; `UPPER_CASE` for unit-enum class constants.
- **Tables are the main data interface**: `df = etabs.database.read(table_key, to_dataframe=True)` returns a pandas DataFrame; `etabs.database.write(table_key=..., data=df)` writes back. Prefer this over low-level COM calls.
- **Units**: switch with the `change_unit` decorator from [src/etabs_api/python_functions.py](src/etabs_api/python_functions.py) (e.g. `@change_unit(self.SapModel, 'N', 'mm')`) rather than hand-editing units; it restores the prior units afterward. Unit enums (`force_units`, `length_units`, `enum_units`) live on `EtabsModel`.
- Don't uncomment/enable the `comtypes.client.gen_dir` lines in `etabs_obj.py` — stale COM caches cause errors; [src/etabs_api/clear_comtypes_cache.py](src/etabs_api/clear_comtypes_cache.py) exists to clear them.

## Tests

Run from the [test/](test/) folder (config in [test/pytest.ini](test/pytest.ini), helper in [test/run_tests.py](test/run_tests.py)):

```bash
cd test
python run_tests.py --unit          # no ETABS needed (marker: unit)
python run_tests.py --integration   # requires ETABS running (marker: integration)
python run_tests.py --coverage      # HTML + term coverage
python run_tests.py --test-file test_area.py
```

- `--strict-markers` is on. Tag every test with a registered marker (`unit`, `integration`, `slow`, `section`, `getmethod`, `selectmethod`). Add new markers to `pytest.ini` first.
- Integration tests use the shared ETABS fixture in [test/shayesteh.py](test/shayesteh.py) (attaches to a running instance or opens a temp copy). [test/conftest.py](test/conftest.py) inserts `src/` on `sys.path` and provides lightweight `Dummy*` stubs for ETABS-free unit tests — prefer stubs/mocks when no COM call is required.

## Optional features

Extras (see [pyproject.toml](pyproject.toml)): `plot` (matplotlib), `dxf` (ezdxf), `rebars` (matplotlib + ezdxf), `dev` (pytest). Guard imports of these so the core package works without them.

- [rebars/](rebars/): standalone slab-rebar tooling — `optimizer.py` turns required-area envelopes into buildable bar pieces; `constructability.py` scores layouts (R1–R7 rules). DXF export quirks are recorded in repo memory (`/memories/repo/dxf-notes.md`).
- [src/etabs_api/freecad_funcs.py](src/etabs_api/freecad_funcs.py): optional FreeCAD geometry/UI + `pywinauto` window automation — only loaded when running inside FreeCAD.
