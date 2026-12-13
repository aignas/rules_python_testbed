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

# Test bazel-contrib/rules_python at a ref: main, release (the pinned
# release), latest-release, a branch, a tag or a commit.
./run_all.sh --base main litellm

# Cherry-pick the pull requests of fixes.json on top of the base (main by
# default), see "rules_python fixes" below.
./run_all.sh --fix 4636 litellm
./run_all.sh --fix 4636 --fix 4637 --ci litellm pydantic-ai crewAI
./run_all.sh --all-fixes

# Any other pull request, also one of a fork.
./run_all.sh --fix 4700 --fix 'aignas/rules_python#61' warp

# Only one scenario (also if it is left to CI), platform or Python version.
./run_all.sh --fix 4637 --scenario workspace-all-extras-dev \
    --platform windows_x86_64 pydantic-ai

# Check that the pull requests of fixes.json change the results as declared.
./verify_fixes.sh
./verify_fixes.sh --fix 4637 --harness pydantic-ai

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

The extras and the groups of a scenario that are items of the `conflicts` of
the lock file are selected with the `_variants` flag of the hub, e.g.
`--@pypi//_variants=group_django-polymorphic_dj52`, the flag of `rules_pycross`
and of rules_python with
[aignas/rules_python#96](https://github.com/aignas/rules_python/pull/96). A
rules_python without the flag fails those scenarios.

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
| `fixes.json` | the rules_python pull requests for the findings and the results that they change |
| `verify_fixes.sh` | checks that the pull requests change the results as declared |
| `harnesses/<name>/` | the files copied into a checkout: `MODULE.bazel`, `BUILD.bazel`, ... |
| `common/` | the files copied into `_parity/` of every checkout |
| `tools/` | the implementation of the scripts |
| `baselines/` | the recorded results, compared in CI with `tools/report.py --check` |
| `baselines/fixes/<id>/` | the recorded results with a pull request of `fixes.json` applied |
| `checkouts/`, `results/`, `.rules_python/` | gitignored |

## Catalog

Baselines: rules_python `2.5.2` (the latest release in the BCR) and `main` at
`bc8aab80` (2026-12-12). The two give the same results for every scenario. The
exact commits and scenarios are in [`manifest.json`](manifest.json), the
recorded results in [`baselines/`](baselines/). The numbers are scenario ×
platform × Python version results, as run in CI with `--ci`.

| Harness | Upstream and commit | `uv.lock` | Py | Features exercised | Baseline (`2.5.2` and `main`) |
|---|---|---|---|---|---|
| [`airflow`](harnesses/airflow/) | [apache/airflow](https://github.com/apache/airflow) @ `bf472627` | 3.3 MB, 1009 packages, 143 members, 18 forked packages | 3.12, 3.14 | giant workspace, one `extra` conflict in a provider, a direct URL wheel | **analysis failure** 30/30: `conflicts` ([#1](https://github.com/aignas/rules_python_testbed/issues/1)) |
| [`litellm`](harnesses/litellm/) | [BerriAI/litellm](https://github.com/BerriAI/litellm) @ `f77bd937` | 2.3 MB, 479 packages, 4 members, 22 forked packages | 3.12, 3.14 | workspace, 15 extras, 7 groups, a direct URL sdist, a cycle through the root project | **analysis failure** 21/21: direct URL sdist ([#3](https://github.com/aignas/rules_python_testbed/issues/3)); with [the fix](#rules_python-fixes): extras union |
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

The pull requests are in [rules_python fixes](#rules_python-fixes).

| Issue | Classification | Pull requests |
|---|---|---|
| [#1](https://github.com/aignas/rules_python_testbed/issues/1) uv `conflicts`: the hub fails with "attempting to override an existing repo" | known gap | fix in progress: the fork drafts [aignas/rules_python#95](https://github.com/aignas/rules_python/pull/95) (default items) and [aignas/rules_python#96](https://github.com/aignas/rules_python/pull/96) (`_variants` flags); related: [aignas/rules_python#61](https://github.com/aignas/rules_python/pull/61), only a clearer error |
| [#2](https://github.com/aignas/rules_python_testbed/issues/2) every distribution gets all of the extras recorded in the lock file | known gap | nothing fixes it yet; partial: the extras rework [bazel-contrib/rules_python#4626](https://github.com/bazel-contrib/rules_python/pull/4626) to [#4631](https://github.com/bazel-contrib/rules_python/pull/4631), which does not change the union |
| [#3](https://github.com/aignas/rules_python_testbed/issues/3) a direct URL sdist fails the module extension | rules_python bug | fix: [bazel-contrib/rules_python#4636](https://github.com/bazel-contrib/rules_python/pull/4636) |
| [#4](https://github.com/aignas/rules_python_testbed/issues/4) `platform_machine == 'AMD64'` is false on Windows | rules_python bug | fix: [bazel-contrib/rules_python#4637](https://github.com/bazel-contrib/rules_python/pull/4637) |
| [#5](https://github.com/aignas/rules_python_testbed/issues/5) `platform_machine == 'aarch64'` is true on macOS arm64 | rules_python bug: the `platform_machine` aliases were by design, but differ from uv | fix: [bazel-contrib/rules_python#4637](https://github.com/bazel-contrib/rules_python/pull/4637) |

## rules_python fixes

The pull requests for the findings are in [`fixes.json`](fixes.json), which
the table is generated from (`python3 tools/fixes.py readme --write`). The
kind is `fix` for a pull request that fixes the issue, `partial` for a part of
the work that does not change the result yet and `related` for one that does
not fix it.

One of the issues has no fix:

- The extras union
  ([#2](https://github.com/aignas/rules_python_testbed/issues/2)): no pull
  request fixes it. The `partial` stack adds the targets per extra, and the
  hub still depends on all of them.

<!-- fixes:begin (generated by tools/fixes.py, do not edit) -->
| Pull request | Kind | What it does | Issue | Results, before → after | Status | Verify |
|---|---|---|---|---|---|---|
| [bazel-contrib/rules_python#4636](https://github.com/bazel-contrib/rules_python/pull/4636) | fix | fix(pypi): support uv.lock sdists with a direct URL source: the module extension no longer fails on a `uv.lock` package with a direct URL sdist, and the sdist is built from the URL; what is left on macOS is the `greenlet` difference of #5, which bazel-contrib/rules_python#4637 fixes | [#3](https://github.com/aignas/rules_python_testbed/issues/3) (upstream [bazel-contrib/rules_python#4650](https://github.com/bazel-contrib/rules_python/issues/4650)) | `litellm` `proxy` on `osx_aarch64`: analysis-failure → **diff**<br>`litellm` `workspace-all-extras-dev` on `osx_aarch64`: analysis-failure → **diff**<br>`litellm` `workspace-all-extras-dev`: analysis-failure → **pass**<br>`litellm` every scenario: analysis-failure → **extras-union** | open | `./verify_fixes.sh --fix 4636` |
| [bazel-contrib/rules_python#4637](https://github.com/bazel-contrib/rules_python/pull/4637) | fix | fix(pypi): use the platform_machine values of each OS in the markers: `platform_machine` is what CPython reports for the OS and CPU (`AMD64` on Windows, `arm64` on macOS) instead of the Bazel CPU name with aliases | [#4](https://github.com/aignas/rules_python_testbed/issues/4), [#5](https://github.com/aignas/rules_python_testbed/issues/5) (upstream [bazel-contrib/rules_python#4651](https://github.com/bazel-contrib/rules_python/issues/4651), [bazel-contrib/rules_python#4652](https://github.com/bazel-contrib/rules_python/issues/4652)) | `pydantic-ai` `workspace-all-extras-dev` on `windows_x86_64`: diff → **pass**<br>`crewAI` `crewai-all-extras` on `osx_aarch64`: diff → **extras-union**<br>`crewAI` `tools-all-extras` on `osx_aarch64`: diff → **extras-union**<br>`crewAI` `tools-all-extras` on `windows_x86_64`: diff → **extras-union** | open (draft) | `./verify_fixes.sh --fix 4637` |
| [bazel-contrib/rules_python#4631](https://github.com/bazel-contrib/rules_python/pull/4631), the top of the stack [#4626](https://github.com/bazel-contrib/rules_python/pull/4626), [#4627](https://github.com/bazel-contrib/rules_python/pull/4627), [#4628](https://github.com/bazel-contrib/rules_python/pull/4628), [#4629](https://github.com/bazel-contrib/rules_python/pull/4629), [#4630](https://github.com/bazel-contrib/rules_python/pull/4630) | partial | feat(pypi): accept an extra in the requirement macro: the top of the stack that adds a target per extra; the hub targets still depend on every extra recorded in the lock file, so the extras union is not fixed: `pydantic-ai` `default` was measured at 114 distributions where uv installs 91 | [#2](https://github.com/aignas/rules_python_testbed/issues/2) | `pydantic-ai` `default`: unchanged | open (draft) | `./verify_fixes.sh --fix 4631` |
| [aignas/rules_python#61](https://github.com/aignas/rules_python/pull/61) | related | fix(pypi): explain the conflicting lock entries of a package: only a clearer error message for a `uv.lock` with `conflicts`; nothing implements the support for them yet, so the result stays an analysis failure | [#1](https://github.com/aignas/rules_python_testbed/issues/1) | `warp` every scenario: unchanged | open (draft) | `./verify_fixes.sh --fix fork-61` |
| [aignas/rules_python#95](https://github.com/aignas/rules_python/pull/95) | fix | feat(pypi): support uv conflicts in uv.lock files: a `uv.lock` with `conflicts` loads and resolves like `uv sync` without `--extra`/`--group`: the default items only; the scenarios that enable a conflict item still differ until the `_variants` flags of the follow-up select them | [#1](https://github.com/aignas/rules_python_testbed/issues/1) | `warp` `default`: analysis-failure → **pass**<br>`warp` `examples-dev`: analysis-failure → **pass**<br>`docling-serve` `default`: analysis-failure → **pass**<br>`django-polymorphic` `default`: analysis-failure → **pass**<br>`datamodel-code-generator` `default`: analysis-failure → **pass**<br>`airflow` `default`: analysis-failure → **extras-union**<br>`posthog` `default`: unchanged | open (draft) | `./verify_fixes.sh --fix fork-95` |
| [aignas/rules_python#96](https://github.com/aignas/rules_python/pull/96) | fix | feat(pypi): select uv conflict variants with the rules_pycross flags: the `_variants` flags of the hub select the `conflicts` items like in `rules_pycross`; the harness passes `--@pypi//_variants=<items>` for the extras and groups of a scenario that are conflict items, which then match uv; on top of fork-95 | [#1](https://github.com/aignas/rules_python_testbed/issues/1) | `django-polymorphic` `dj52-psycopg3-test`: analysis-failure → **pass**<br>`django-polymorphic` `dj61-psycopg2-mysqlclient2x` on `windows_x86_64`: analysis-failure → **pass**<br>`django-polymorphic` `dev` on `windows_x86_64`: analysis-failure → **pass**<br>`warp` `torch-cu13-tests`: analysis-failure → **pass**<br>`warp` `torch-cu12`: analysis-failure → **diff**<br>`datamodel-code-generator` `black22-isort6`: analysis-failure → **extras-union**<br>`datamodel-code-generator` `blacklatest-isort7`: analysis-failure → **extras-union**<br>`datamodel-code-generator` `dev`: analysis-failure → **pass**<br>`docling-serve` `group-pypi-all-extras`: analysis-failure → **pass**<br>`docling-serve` `group-cpu` on `osx_aarch64`: analysis-failure → **pass**<br>`docling-serve` `group-cpu` on `linux_x86_64`: analysis-failure → **extras-union** | open (draft) | `./verify_fixes.sh --fix fork-96` |
<!-- fixes:end -->

To see the results with a pull request applied, and to check that they are
the declared ones:

```shell
# The results with the pull requests on top of bazel-contrib/rules_python main.
./run_all.sh --fix 4637 --ci pydantic-ai crewAI

# Run the declared scenarios with and without each of them and compare.
./verify_fixes.sh --fix 4636 --fix 4637
```

`--fix` takes an id of `fixes.json`, the number of any other
bazel-contrib/rules_python pull request, or `<owner>/<repo>#<number>` for a
pull request of a fork. `--all-fixes` is all of the entries of the kind `fix`.
`--base` is what they are applied to: `main` by default, `release` for the
pinned release, `latest-release`, or a branch, a tag or a commit.

[`tools/rules_python_checkout.py`](tools/rules_python_checkout.py) prepares
the gitignored `.rules_python/src` and `run_all.sh` passes it to
`--rules-python`. The `refs/pull/<number>/head` of the repository of the pull
request is fetched when the command is run, so the latest push is tested. It
is applied as one three-way merge onto the base, with the merge base of the
head and the upstream `main` as the common ancestor: the net change of the
pull request is cherry-picked as a single commit.

- This works for a pull request that has merge commits, which a cherry-pick
  of each commit does not.
- It does not bring in the rest of `main` when the base is a release, which
  `git merge` would. The fixes may still need a newer base: today none of them
  applies to `2.5.2`.
- A stacked pull request has everything below it in its head, so applying the
  top applies the whole stack. `fork-61` is in a stack of the fork and comes
  with the pull requests below it.
- A conflict stops the run with the name of the pull request and the files. A
  pull request that is already in the base is skipped.

`./verify_fixes.sh` runs the scenarios that an entry declares twice, with and
without the pull request:

- A declared result must change from the `before` status to the `after` one.
- A result declared as unchanged, which is all that `partial` and `related`
  may declare, must not get worse.
- The other results of those scenarios must keep their status and must not be
  worse than in `baselines/<harness>/`.
- A result recorded in `baselines/fixes/<id>/<harness>.json` must be the same
  in every detail. `--update` records the results.

CI does this for every entry in the
[`fixes` workflow](.github/workflows/fixes.yml), which can also be started by
hand with the number of any pull request. When a pull request merges, set its
`status` (`python3 tools/fixes.py status --update` reads it from GitHub),
record the `main` baseline again and close the issue.

## Coverage gaps

The features that rules_python lacks compared with `rules_pycross` are tracked
in [aignas/rules_python#73](https://github.com/aignas/rules_python/issues/73).

| Gap | What is missing |
|---|---|
| uv `conflicts` | 6 of the 10 lock files cannot be analyzed with a released rules_python ([#1](https://github.com/aignas/rules_python_testbed/issues/1)); with the fork drafts `fork-95` and `fork-96` they load and the conflict scenarios are compared |
| `poetry.lock`, `pdm.lock` | not read by rules_python; they would have to be exported to `requirements.txt` first, which is a different code path |
| `pylock.toml` (PEP 751) | not supported by rules_python yet (bazel-contrib/rules_python#2787) |
| `requirements.txt` | the `requirements_lock` and `requirements_by_platform` code paths, e.g. with `uv export` or `uv pip compile --universal` of the same projects |
| Platforms | `linux_aarch64`, musl, free-threaded and Windows arm64 are configured in the hubs or easy to add, but no scenario uses them |
| sdists | the packages without a wheel are built by `pip` on the host when a scenario needs them; whether the result is the same as what uv builds is not compared |
| Runtime | only `pydantic-ai` and `litellm` have a `py_test` that imports a few packages on the host (`bazel test //:smoke_test` in the checkout), and it is not run by `run_all.sh` |
| Wheel selection | which wheel file is picked for a platform is not compared with uv, only the name and the version |
