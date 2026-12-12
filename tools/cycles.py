"""Print the dependency cycles between the distributions of a uv.lock.

rules_python cannot analyze a dependency cycle unless it is listed in
`pip.parse(experimental_requirement_cycles = ...)`. The output can be pasted
into the MODULE.bazel of a harness.

The edges are followed without evaluating the markers, so a cycle that only
exists for one platform or one extra is also printed.
"""

import argparse
import json
import sys

from packaging.utils import canonicalize_name

import uvlock


def cycles(lock):
    """Returns the strongly connected components with more than one name."""
    graph = {}
    for pkg in lock.packages:
        if lock.is_member(pkg):
            continue
        deps = graph.setdefault(canonicalize_name(pkg["name"]), set())
        tables = [pkg.get("dependencies", [])]
        tables += pkg.get("optional-dependencies", {}).values()
        for table in tables:
            for dep in table:
                deps.add(canonicalize_name(dep["name"]))
    for name, deps in graph.items():
        deps.discard(name)
        deps &= set(graph)

    # Tarjan's algorithm without recursion: the lock files are deep.
    index = {}
    low = {}
    on_stack = set()
    stack = []
    result = []
    for start in sorted(graph):
        if start in index:
            continue
        work = [(start, iter(sorted(graph[start])))]
        index[start] = low[start] = len(index)
        stack.append(start)
        on_stack.add(start)
        while work:
            node, it = work[-1]
            for dep in it:
                if dep not in index:
                    index[dep] = low[dep] = len(index)
                    stack.append(dep)
                    on_stack.add(dep)
                    work.append((dep, iter(sorted(graph[dep]))))
                    break
                if dep in on_stack:
                    low[node] = min(low[node], index[dep])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    component = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        component.append(member)
                        if member == node:
                            break
                    if len(component) > 1:
                        result.append(sorted(component))
    return sorted(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lock", help="the path to the uv.lock")
    args = parser.parse_args()
    groups = {group[0]: group for group in cycles(uvlock.Lock(args.lock))}
    json.dump(groups, sys.stdout, indent=4)
    print()


if __name__ == "__main__":
    main()
