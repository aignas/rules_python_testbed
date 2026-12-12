"""Report the PyPI distributions in the dependency closure of a target.

rules_python tags the targets of a distribution with `pypi_name=<name>` and
`pypi_version=<version>`. The aspect walks the `deps` edges and records every
tagged target together with the distributions that it depends on directly, for
the configuration (platform, Python version) of the build.

The output is a JSON file, so that it can be compared with what `uv` installs
without building or importing anything: the wheels are only downloaded and
extracted to read their metadata.
"""

ParityInfo = provider(
    doc = "The distributions in the dependency closure of a target.",
    fields = {
        "dists": "list[str]: `name==version` of the target itself, or of " +
                 "its direct dependencies if the target is not a distribution",
        "nodes": "depset[str]: JSON objects with the `id` and the `deps` of " +
                 "the distributions in the closure",
    },
)

def _dist_id(tags):
    name = None
    version = None
    for tag in tags:
        if tag.startswith("pypi_name="):
            name = tag[len("pypi_name="):]
        elif tag.startswith("pypi_version="):
            version = tag[len("pypi_version="):]
    if name == None or version == None:
        return None
    return "{}=={}".format(name, version)

def _parity_aspect_impl(target, ctx):
    dep_dists = {}
    transitive = []
    for dep in getattr(ctx.rule.attr, "deps", []):
        if ParityInfo not in dep:
            continue
        for dist in dep[ParityInfo].dists:
            dep_dists[dist] = None
        transitive.append(dep[ParityInfo].nodes)

    dist = _dist_id(ctx.rule.attr.tags)
    if dist == None:
        # Not a distribution, e.g. the target of a dependency cycle group:
        # pass the distributions through.
        return [ParityInfo(
            dists = sorted(dep_dists),
            nodes = depset(transitive = transitive),
        )]

    node = json.encode({
        "deps": sorted(dep_dists),
        "id": dist,
        "label": str(target.label),
    })
    return [ParityInfo(
        dists = [dist],
        nodes = depset([node], transitive = transitive),
    )]

parity_aspect = aspect(
    implementation = _parity_aspect_impl,
    attr_aspects = ["deps"],
)

def _parity_report_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name + ".parity.json")
    args = ctx.actions.args()
    args.set_param_file_format("multiline")
    args.add_all(depset(transitive = [d[ParityInfo].nodes for d in ctx.attr.deps]))
    ctx.actions.write(out, args)
    return [DefaultInfo(files = depset([out]))]

parity_report = rule(
    implementation = _parity_report_impl,
    doc = "Writes the distributions in the closure of `deps`, a JSON per line.",
    attrs = {
        "deps": attr.label_list(aspects = [parity_aspect]),
    },
)
