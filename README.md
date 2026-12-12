# rules_python testbed

Testing [rules_python](https://github.com/bazel-contrib/rules_python) against
third-party projects: a stress-test harness for the PyPI integration
(`pip.parse(uv_lock = ...)`) that checks that rules_python depends on exactly
the distributions that [uv](https://docs.astral.sh/uv/) would install from the
same `uv.lock`.

The design follows
[jvolkman/pycross_testbed](https://github.com/jvolkman/pycross_testbed), which
does the same for `rules_pycross`, and the upstream commits pinned here were
taken from its catalog. Thank you!

> [!NOTE]
> This is a development tool for rules_python, not a set of maintained Bazel
> builds of the upstream projects. No third-party source code or lock file is
> stored here: `./setup.sh` fetches the pinned upstream commits into the
> gitignored `checkouts/` and copies the small harness files from `harnesses/`
> on top.

## Quick start

Requires `git`, `python3` with the `packaging` module, `uv` and `bazel` or
`bazelisk`.

```shell
# Fetch the pinned upstream checkouts and overlay the harness files.
./setup.sh

# Run the parity check for all of the harnesses.
./run_all.sh

# Only some of them.
./run_all.sh litellm warp

# Test a local rules_python checkout or worktree without editing MODULE.bazel.
./run_all.sh --rules-python ../rules_python

# Do not reuse the analysis results of an earlier run.
./run_all.sh --nocache airflow

# Also run the big scenarios that are left to CI by default.
./run_all.sh --ci airflow

# Only check the uv side: no Bazel needed, takes seconds.
./run_all.sh --no-bazel
```

The results are printed and written to `results/<harness>/<label>.json`;
`python3 tools/report.py <harness> <label>` prints them as Markdown.

## What is compared

A *scenario* is what one would pass to `uv sync`: the workspace members, the
extras and the dependency groups. Every scenario is evaluated for a number of
*environments*: a target platform and a Python version. The scenarios are in
[`manifest.json`](manifest.json).

**Expected** is what uv installs. Nothing is installed to find out:

- The set of `name==version` is `uv export --frozen --no-emit-workspace` with
  the flags of the scenario. uv prints every requirement with the marker under
  which it is installed, and the markers are evaluated with
  [`packaging`](https://packaging.pypa.io/) for the target environment
  ([`tools/envs.py`](tools/envs.py)). This is exact: `uv sync` does the same
  walk of the lock file with the same marker evaluation.
- The dependency edges are not printed by `uv export`, so
  [`tools/uvlock.py`](tools/uvlock.py) walks the `dependencies`,
  `optional-dependencies` and `dev-dependencies` of the lock file itself. The
  set of distributions from the walk must be the same as the one from
  `uv export`, otherwise the scenario is a `harness-error` and not a finding.

**Actual** is the dependency closure in Bazel. The workspace members are not
part of a rules_python hub, so the walk above also yields the distributions
that the members of the scenario depend on directly. For each of them
[`common/parity.bzl`](common/parity.bzl) has a `parity_report` rule with an
aspect that follows the `deps` of `@pypi//<name>:pkg` and records the
`pypi_name=`/`pypi_version=` tags and the direct dependencies of every
distribution, for `--platforms` and the `python_version` flag of the
environment. Only the analysis phase is needed: Bazel downloads the wheels to
read their `METADATA`, but nothing is built, installed or imported.

The differences are reported per scenario and environment:

| Kind | Meaning |
|---|---|
| `missing` | uv installs the distribution, rules_python does not depend on it |
| `extra` | rules_python depends on a distribution that uv does not install |
| `version` | both have the distribution, in different versions |
| `missing_edges`, `extra_edges` | both have the two distributions, only one side has the dependency between them |
| `analysis_failures` | the hub targets that Bazel could not analyze, with the errors |
| `extras_union` | see below |

rules_python gives a distribution all of the extras that the lock file records
for it, no matter how it is reached, where uv only enables the extras that
were requested on the way. The extra distributions and edges that this model
explains are counted as `extras_union` and do not make a scenario fail, so
that they do not hide the other differences.

## Layout

| Path | Contents |
|---|---|
| `manifest.json` | the upstream repositories, the pinned commits and the scenarios |
| `setup.sh` | fetches the checkouts and overlays the harness files |
| `run_all.sh` | runs the parity check |
| `harnesses/<name>/` | the files copied into a checkout: `MODULE.bazel`, `BUILD.bazel`, ... |
| `common/` | the files copied into `_parity/` of every checkout |
| `tools/` | the implementation of the scripts |
| `baselines/` | the recorded results, compared in CI with `tools/report.py --check` |
| `checkouts/`, `results/` | gitignored |

## Catalog

Baselines: rules_python `2.5.2` (the latest release in the BCR) and `main` at
`bc8aab80` (2026-12-12). The two give the same results for every scenario. The
exact commits and scenarios are in [`manifest.json`](manifest.json), the
recorded results in [`baselines/`](baselines/). The numbers are scenario ×
platform × Python version results, as run in CI with `--ci`.

| Harness | Upstream and commit | `uv.lock` | Py | Features exercised | Baseline (`2.5.2` and `main`) |
|---|---|---|---|---|---|
| [`airflow`](harnesses/airflow/) | [apache/airflow](https://github.com/apache/airflow) @ `bf472627` | 3.3 MB, 1009 packages, 143 members, 18 forked packages | 3.12, 3.14 | giant workspace, one `extra` conflict in a provider, a direct URL wheel | **analysis failure** 30/30: `conflicts` ([#1](https://github.com/aignas/rules_python_testbed/issues/1)) |
| [`litellm`](harnesses/litellm/) | [BerriAI/litellm](https://github.com/BerriAI/litellm) @ `f77bd937` | 2.3 MB, 479 packages, 4 members, 22 forked packages | 3.12, 3.14 | workspace, 15 extras, 7 groups, a direct URL sdist, a cycle through the root project | **analysis failure** 21/21: direct URL sdist ([#3](https://github.com/aignas/rules_python_testbed/issues/3)); with the fix: extras union |
| [`pydantic-ai`](harnesses/pydantic-ai/) | [pydantic/pydantic-ai](https://github.com/pydantic/pydantic-ai) @ `682bb8e3` | 1.9 MB, 455 packages, 9 members, 8 forked packages | 3.12, 3.14 | workspace, 31 extras, a git source, packages forked by Python version | 5 pass, 6 extras union ([#2](https://github.com/aignas/rules_python_testbed/issues/2)), **1 diff** on Windows ([#4](https://github.com/aignas/rules_python_testbed/issues/4)) |
| [`crewAI`](harnesses/crewAI/) | [crewAIInc/crewAI](https://github.com/crewAIInc/crewAI) @ `77237aec` | 1.9 MB, 531 packages, 6 members, 21 forked packages | 3.12, 3.13 | workspace without a root project, platform marker heavy | 12 extras union, **3 diff**: Windows ([#4](https://github.com/aignas/rules_python_testbed/issues/4)) and macOS ([#5](https://github.com/aignas/rules_python_testbed/issues/5)) |
| [`lerobot`](harnesses/lerobot/) | [huggingface/lerobot](https://github.com/huggingface/lerobot) @ `712d75a8` | 1.3 MB, 342 packages | 3.12, 3.13 | 87 extras, torch, a custom index | 5 pass (`default`, also with torch on Linux), **analysis failure** 4: the `labmaze` sdist is built with `pip` on the host and needs Bazel and a C++ compiler (environment, not a parity diff) |
| [`posthog`](harnesses/posthog/) | [PostHog/posthog](https://github.com/PostHog/posthog) @ `559d4248` | 1.1 MB, 627 packages, 4 members | 3.14 | git sources, sdists, a `group` conflict, a dependency cycle (`lxml`), a custom index | **analysis failure** 10/10: `conflicts` ([#1](https://github.com/aignas/rules_python_testbed/issues/1)) |
| [`docling-serve`](harnesses/docling-serve/) | [docling-project/docling-serve](https://github.com/docling-project/docling-serve) @ `0917fbe2` | 5.9 MB, 452 packages, 69 forked packages | 3.12, 3.14 | 7-way `group` conflict, 6 custom indexes | **analysis failure** 5/5: `conflicts` ([#1](https://github.com/aignas/rules_python_testbed/issues/1)) |
| [`warp`](harnesses/warp/) | [NVIDIA/warp](https://github.com/NVIDIA/warp) @ `485eeefc` | 0.7 MB, 134 packages, 15 forked packages | 3.12, 3.14 | 3 overlapping `extra` and `group` conflicts, 2 custom indexes | **analysis failure** 16/16: `conflicts` ([#1](https://github.com/aignas/rules_python_testbed/issues/1)) |
| [`datamodel-code-generator`](harnesses/datamodel-code-generator/) | [koxudaxi/datamodel-code-generator](https://github.com/koxudaxi/datamodel-code-generator) @ `a1f10b77` | 0.7 MB, 161 packages | 3.12, 3.14 | 4-way and 5-way `group` conflicts that share a group | **analysis failure** 30/30: `conflicts` ([#1](https://github.com/aignas/rules_python_testbed/issues/1)) |
| [`django-polymorphic`](harnesses/django-polymorphic/) | [django-commons/django-polymorphic](https://github.com/django-commons/django-polymorphic) @ `81b819cf` | 0.5 MB, 131 packages | 3.12, 3.14 | 3 independent 2-way `group` conflicts | **analysis failure** 24/24: `conflicts` ([#1](https://github.com/aignas/rules_python_testbed/issues/1)) |

The uv side of all of the scenarios is consistent: for each of the 172
results the walk of the lock file gives the same distributions as `uv export`,
also for the lock files with `conflicts`.

## Findings

| Issue | Classification | Fix |
|---|---|---|
| [#1](https://github.com/aignas/rules_python_testbed/issues/1) uv `conflicts`: the hub fails with "attempting to override an existing repo" | known gap | - |
| [#2](https://github.com/aignas/rules_python_testbed/issues/2) every distribution gets all of the extras recorded in the lock file | known gap; not changed by the extras rework in bazel-contrib/rules_python#4626 to #4631 as of `66d459a1` | - |
| [#3](https://github.com/aignas/rules_python_testbed/issues/3) a direct URL sdist fails the module extension | rules_python bug | [aignas/rules_python#56](https://github.com/aignas/rules_python/pull/56) |
| [#4](https://github.com/aignas/rules_python_testbed/issues/4) `platform_machine == 'AMD64'` is false on Windows | rules_python bug | [aignas/rules_python#57](https://github.com/aignas/rules_python/pull/57) |
| [#5](https://github.com/aignas/rules_python_testbed/issues/5) `platform_machine == 'aarch64'` is true on macOS arm64 | differs from uv by design | - |

## Coverage gaps

| Gap | What is missing |
|---|---|
| uv `conflicts` | 6 of the 10 lock files cannot be analyzed at all ([#1](https://github.com/aignas/rules_python_testbed/issues/1)), so nothing else in them is compared: git sources and the dependency cycle in `posthog`, the custom indexes in `docling-serve` and `warp` |
| `poetry.lock`, `pdm.lock` | not read by rules_python; they would have to be exported to `requirements.txt` first, which is a different code path |
| `pylock.toml` (PEP 751) | not supported by rules_python yet (bazel-contrib/rules_python#2787) |
| `requirements.txt` | the `requirements_lock` and `requirements_by_platform` code paths, e.g. with `uv export` or `uv pip compile --universal` of the same projects |
| Platforms | `linux_aarch64`, musl, free-threaded and Windows arm64 are configured in the hubs or easy to add, but no scenario uses them |
| sdists | the packages without a wheel are built by `pip` on the host when a scenario needs them; whether the result is the same as what uv builds is not compared |
| Runtime | only `pydantic-ai` and `litellm` have a `py_test` that imports a few packages on the host (`bazel test //:smoke_test` in the checkout), and it is not run by `run_all.sh` |
| Wheel selection | which wheel file is picked for a platform is not compared with uv, only the name and the version |
