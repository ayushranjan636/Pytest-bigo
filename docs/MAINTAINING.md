# Maintainer guide: from this folder to a published project

This guide is for you, the owner. It goes step by step from this folder to a live GitHub repository and a package anyone can `pip install`.

## 0. Project identity

This repository belongs to **Ayush Ranjan** (`ayushranjan636`) and uses the
`https://github.com/ayushranjan636/Pytest-bigo` remote. The author and project
links are already set in `pyproject.toml`; `LICENSE` credits Ayush Ranjan.

## 1. Run it locally

```bash
cd pytest-bigo
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

pytest -n auto                     # ~130 tests, about 30 s
pytest examples/ -v                # see the plugin in action (one test fails on purpose)
python examples/accuracy_check.py  # accuracy benchmark
bigo --help                        # the CLI
```

## 2. Put it on GitHub

1. Create an **empty** repository named `pytest-bigo` on github.com (no README, licence or .gitignore, since the project already has them).
2. Push it:
   ```bash
   git init
   git add .
   git commit -m "pytest-bigo 1.0.0"
   git branch -M main
   git remote add origin https://github.com/ayushranjan636/Pytest-bigo.git
   git push -u origin main
   ```
3. Open the **Actions** tab. CI runs lint, type checks, tests on 15 OS/Python combinations, the accuracy benchmark, and a build check. Everything should be green before you release.
4. Optional but recommended: **Settings → Branches → Add rule** for `main`, requiring the CI checks to pass before merging.

## 3. Publish to PyPI (one-time setup)

The release workflow uses **trusted publishing**, so no API tokens are stored anywhere.

1. Create an account on [pypi.org](https://pypi.org) and turn on two-factor authentication.
2. Go to **Your account → Publishing → Add a new pending publisher** and enter:
   - PyPI project name: `pytest-bigo`
   - Owner: your GitHub username
   - Repository: `pytest-bigo`
   - Workflow name: `ci.yml`
   - Environment: `pypi`
3. On GitHub: **Settings → Environments → New environment** named `pypi`. You can add yourself as a required reviewer so every release waits for your click.

## 4. Release

```bash
# 1. bump `version` in pyproject.toml and `__version__` in src/pytest_bigo/__init__.py
# 2. add a section to CHANGELOG.md
git commit -am "Release 1.0.1"
git tag v1.0.1
git push origin main --tags
```

The tag starts the `publish` job. It runs only if lint, tests, the accuracy benchmark and the build all pass. A few minutes later, `pip install pytest-bigo` installs the new version.

**Versioning:** bug fix → `1.0.1`; new feature that breaks nothing → `1.1.0`; breaking change → `2.0.0`. Changes to `.bigo.json` must stay readable by older baselines. If the format ever changes, bump `BASELINE_VERSION` in `plugin.py` and handle the old format.

**Before your first real release,** you can rehearse on [test.pypi.org](https://test.pypi.org) with the same steps and a separate pending publisher.

## 5. After launch

- **Find real bugs first.** Add pytest-bigo to 3–5 popular open-source Python projects locally and note every wrong classification or confusing message. That's the fastest way to make it truly production-proven.
- **Write the launch post** around one real catch, e.g. "found an O(n²) in project X". Post it on r/Python, Hacker News ("Show HN") and Python Discord.
- **Triage issues weekly.** Label wrong-classification reports `accuracy` and add the case to `examples/accuracy_check.py` once it's fixed, so it never comes back.
- Dependabot opens monthly PRs to keep GitHub Actions and tools current. Merge them when CI is green.

## Roadmap ideas

- Memory complexity (via `tracemalloc`) using the same fitting engine
- A GitHub Action that comments the report on pull requests
- Official PyPy support (needs JIT warm-up handling)
- Multi-variable complexity, e.g. O(n·m)
