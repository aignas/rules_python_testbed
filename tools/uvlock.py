"""What `uv` installs from a `uv.lock`, without installing anything.

There are two independent sources of the expected state:

* `export()` asks `uv export --frozen` for the packages of a selection and
  evaluates the markers that it prints for a target environment. This is the
  source of truth for the set of `name==version` and it is exact: `uv sync`
  uses the same graph walk and the same marker evaluation.
* `walk()` walks the dependency edges of the lock file in Python. It is needed
  for the per-package edges, which `uv export` does not print, and for the
  packages that the roots of the selection depend on directly.

The two are compared for every scenario, so a mistake in `walk()` is reported
as a harness error instead of a parity diff.
"""

import dataclasses
import pathlib
import re
import subprocess
import tomllib

from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

# How uv spells the `conflicts` of the lock in the markers of the edges, e.g.
# `extra == 'extra-9-warp-lang-torch-cu12'` or
# `extra != 'group-13-docling-serve-cpu'`.
_CONFLICT_MARKER = re.compile(
    r"""extra\s*(==|!=)\s*['"]((?:extra|group|project)-\d+-[^'"]+)['"]"""
)


@dataclasses.dataclass(frozen=True)
class Selection:
    """What to install, the same as the `uv sync`/`uv export` flags."""

    # Workspace members, empty for the project in the directory of the lock.
    packages: tuple = ()
    all_packages: bool = False
    extras: tuple = ()
    all_extras: bool = False
    groups: tuple = ()

    @classmethod
    def from_json(cls, scenario):
        return cls(
            packages=tuple(scenario.get("packages", ())),
            all_packages=scenario.get("all_packages", False),
            extras=tuple(scenario.get("extras", ())),
            all_extras=scenario.get("all_extras", False),
            groups=tuple(scenario.get("groups", ())),
        )

    def uv_args(self):
        # The default groups come from `[tool.uv] default-groups`, list the
        # groups explicitly instead so that the scenario says what it selects.
        args = ["--no-default-groups"]
        if self.all_packages:
            args.append("--all-packages")
        for package in self.packages:
            args += ["--package", package]
        if self.all_extras:
            args.append("--all-extras")
        for extra in self.extras:
            args += ["--extra", extra]
        for group in self.groups:
            args += ["--group", group]
        return args


def canonical_version(version):
    try:
        return str(Version(version))
    except InvalidVersion:
        return version


def evaluate(marker, env, conflict_items=()):
    """Evaluates a uv.lock marker for an environment.

    Args:
        marker: the marker string, may be empty.
        env: the PEP 508 environment.
        conflict_items: the enabled `conflicts` items in the encoding of uv,
            e.g. `extra-9-warp-lang-torch-cu12`.
    """
    if not marker:
        return True

    def _conflict(match):
        enabled = match.group(2) in conflict_items
        if match.group(1) == "!=":
            enabled = not enabled
        # A marker that is always true or always false.
        return "python_version >= '0'" if enabled else "python_version < '0'"

    marker = _CONFLICT_MARKER.sub(_conflict, marker)
    return Marker(marker).evaluate(env | {"extra": ""})


class Lock:
    """A parsed uv.lock."""

    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.data = tomllib.loads(self.path.read_text())
        self.packages = self.data["package"]
        self.by_name = {}
        for pkg in self.packages:
            self.by_name.setdefault(canonicalize_name(pkg["name"]), []).append(pkg)
        self.conflicts = self.data.get("conflicts", [])

    @staticmethod
    def is_member(pkg):
        """Workspace members and other local projects are not distributions."""
        source = pkg.get("source", {})
        return bool({"editable", "virtual", "directory"} & set(source))

    def members(self):
        return [p for p in self.packages if self.is_member(p)]

    def root(self):
        """The project in the directory of the lock file, if there is one."""
        for pkg in self.members():
            source = pkg["source"]
            if source.get("editable", source.get("virtual")) == ".":
                return pkg
        return None

    def find(self, dep):
        """Returns the package that a dependency edge points to."""
        candidates = self.by_name.get(canonicalize_name(dep["name"]), [])
        if "version" in dep:
            candidates = [p for p in candidates if p.get("version") == dep["version"]]
        if "source" in dep:
            candidates = [p for p in candidates if p.get("source") == dep["source"]]
        if len(candidates) != 1:
            raise ValueError(
                f"{self.path}: the edge {dep} matches {len(candidates)} packages"
            )
        return candidates[0]

    def conflict_items(self, selection):
        """The enabled `conflicts` items in the encoding used in the markers."""
        roots = self._roots(selection)
        items = set()
        for pkg in roots:
            name = pkg["name"]
            for extra in self._extras(pkg, selection):
                items.add(f"extra-{len(name)}-{name}-{extra}")
            for group in selection.groups:
                if group in pkg.get("dev-dependencies", {}):
                    items.add(f"group-{len(name)}-{name}-{group}")
        return items

    def _roots(self, selection):
        if selection.all_packages:
            return self.members()
        if selection.packages:
            wanted = {canonicalize_name(p) for p in selection.packages}
            return [
                p for p in self.members() if canonicalize_name(p["name"]) in wanted
            ]
        root = self.root()
        if root is None:
            raise ValueError(f"{self.path}: no root project, select the packages")
        return [root]

    @staticmethod
    def _extras(pkg, selection):
        available = pkg.get("optional-dependencies", {})
        if selection.all_extras:
            return sorted(available)
        return [e for e in selection.extras if e in available]

    def walk(self, selection, env, union_extras=False):
        """Walks the lock from the selection for an environment.

        Args:
            selection: the Selection.
            env: the PEP 508 environment.
            union_extras: model the rules_python behaviour instead of uv: a
                distribution always has all of the extras that the lock
                records for it, no matter how it is reached.

        Returns:
            a Graph.
        """
        conflict_items = self.conflict_items(selection)
        graph = Graph()
        # (id(pkg), table) -> None, where the table is None for the
        # `dependencies`, or `("extra", name)` or `("group", name)`.
        seen = {}
        queue = []

        def _visit(pkg, table):
            key = (id(pkg), table)
            if key not in seen:
                seen[key] = None
                queue.append((pkg, table))

        def _table(pkg, table):
            if table is None:
                return pkg.get("dependencies", [])
            kind, name = table
            if kind == "extra":
                return pkg.get("optional-dependencies", {}).get(name, [])
            return pkg.get("dev-dependencies", {}).get(name, [])

        for root in self._roots(selection):
            _visit(root, None)
            for extra in self._extras(root, selection):
                _visit(root, ("extra", extra))
            for group in selection.groups:
                _visit(root, ("group", group))

        while queue:
            pkg, table = queue.pop()
            graph.add_node(pkg)
            for dep in _table(pkg, table):
                if not evaluate(dep.get("marker", ""), env, conflict_items):
                    continue
                target = self.find(dep)
                extras = dep.get("extra", [])
                if union_extras and not self.is_member(target):
                    extras = sorted(target.get("optional-dependencies", {}))
                _visit(target, None)
                for extra in extras:
                    _visit(target, ("extra", extra))
                graph.add_edge(pkg, target)
        return graph


def dist_id(pkg):
    return f"{canonicalize_name(pkg['name'])}=={canonical_version(pkg['version'])}"


class Graph:
    """The distributions and the edges that are installed for a selection.

    Workspace members are not distributions: an edge from a member is recorded
    as a root, and an edge to a member is replaced by the edges of the member.
    """

    def __init__(self):
        # id(pkg) -> the ids of the packages that it depends on
        self._edges = {}
        # id(pkg) -> pkg
        self._pkgs = {}

    def add_node(self, pkg):
        self._pkgs[id(pkg)] = pkg

    def add_edge(self, src, dst):
        self.add_node(src)
        self.add_node(dst)
        self._edges.setdefault(id(src), set()).add(id(dst))

    def _expand(self, pkg_id):
        """The distributions reached from a package through members only."""
        result = set()
        seen = set()
        stack = [pkg_id]
        while stack:
            current = stack.pop()
            for dst in self._edges.get(current, ()):
                if dst in seen:
                    continue
                seen.add(dst)
                if Lock.is_member(self._pkgs[dst]):
                    stack.append(dst)
                else:
                    result.add(dist_id(self._pkgs[dst]))
        return result

    def dists(self):
        """The set of `name==version` that are installed."""
        return {dist_id(p) for p in self._pkgs.values() if not Lock.is_member(p)}

    def roots(self):
        """The distributions that the workspace members depend on directly."""
        result = set()
        for pkg_id, pkg in self._pkgs.items():
            if Lock.is_member(pkg):
                result |= self._expand(pkg_id)
        return result

    def edges(self):
        """dist id -> the set of the dist ids that it depends on directly."""
        result = {}
        for pkg_id, pkg in self._pkgs.items():
            if Lock.is_member(pkg):
                continue
            result[dist_id(pkg)] = self._expand(pkg_id)
        return result


def export(project_dir, selection, uv="uv"):
    """Runs `uv export --frozen` and returns the requirements that it prints.

    Returns:
        a list of `(name, version or None, marker or None)`; the version is
        None for the direct URL and git requirements.
    """
    cmd = [
        uv,
        "export",
        "--frozen",
        "--no-hashes",
        "--no-header",
        "--no-annotate",
        "--no-emit-workspace",
        "--format=requirements.txt",
        *selection.uv_args(),
    ]
    proc = subprocess.run(
        cmd, cwd=project_dir, capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{proc.stderr.strip()}")

    result = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-e ", "--")):
            continue
        if not re.match(r"[A-Za-z0-9]", line):
            # A local path, e.g. `./vendor/foo`, is not a distribution.
            continue
        req = Requirement(line)
        version = None
        specs = list(req.specifier)
        if len(specs) == 1 and specs[0].operator == "==":
            version = canonical_version(specs[0].version)
        result.append((canonicalize_name(req.name), version, req.marker))
    return result


def export_dists(lock, exported, env):
    """Evaluates the output of `export()` for an environment.

    Returns:
        the set of `name==version` that uv installs in the environment.
    """
    result = set()
    for name, version, marker in exported:
        if marker is not None and not marker.evaluate(env | {"extra": ""}):
            continue
        if version is None:
            # A git or a direct URL requirement: the version is in the lock.
            candidates = [p for p in lock.by_name[name] if "version" in p]
            versions = {canonical_version(p["version"]) for p in candidates}
            version = versions.pop() if len(versions) == 1 else "unknown"
        result.add(f"{name}=={version}")
    return result
