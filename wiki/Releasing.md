# Releasing titan3d to PyPI

The package contains the built web UI. Always make it with `titan3d build`: a plain `uv build` gives a package **without** the UI.

## Before a release

1. Set the same new version in `backend/pyproject.toml` and `frontend/package.json`, then run `uv lock` in `backend/` and `npm install --package-lock-only` in `frontend/`. PyPI never accepts the same version twice.
2. Merge everything to `main` through pull requests that pass CI, which runs only on pull requests to `main`. Then update your checkout.

## Build and check

Needs Node.js 22+ and uv. Stop `npm run dev` first, because the build reinstalls `node_modules`.

```bash
cd backend
uv run titan3d build
```

It builds the UI and the package into `backend/dist/`, then checks the wheel outside the repository, with both `uv tool install` and `uv add`. It publishes nothing.

The checks use the Python version named in the install instructions (`PYTHON` in `packaging.py`). When h5py has wheels for Python 3.15, raise both.

## Publish

Run from `backend/`. Create a token under *Account settings → API tokens*. TestPyPI and PyPI have separate accounts and tokens. Set the token in `UV_PUBLISH_TOKEN`; do not save it in the repository.

```bash
# 1. rehearsal
uv publish --publish-url https://test.pypi.org/legacy/ dist/*

# 2. the real release
uv publish dist/*

# 3. check it, from another folder
uvx --python 3.14 titan3d@1.0.1 --version

# 4. tag the released commit
git tag v1.0.1
git push origin v1.0.1
```
