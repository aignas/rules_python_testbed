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
