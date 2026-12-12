"""The target environments that the scenarios are evaluated for.

The keys are the rules_python platform names (`pip.default(platform = ...)`),
the values are the PEP 508 marker environments that `uv` would see when it
installs on such a machine, plus the Bazel platform from `common/BUILD.bazel`.
"""

_COMMON = {
    "implementation_name": "cpython",
    "platform_python_implementation": "CPython",
    # Not known when cross-building, rules_python leaves them empty as well.
    "platform_release": "",
    "platform_version": "",
}

PLATFORMS = {
    "linux_x86_64": {
        "os_name": "posix",
        "sys_platform": "linux",
        "platform_system": "Linux",
        "platform_machine": "x86_64",
    },
    "linux_aarch64": {
        "os_name": "posix",
        "sys_platform": "linux",
        "platform_system": "Linux",
        "platform_machine": "aarch64",
    },
    "osx_aarch64": {
        "os_name": "posix",
        "sys_platform": "darwin",
        "platform_system": "Darwin",
        "platform_machine": "arm64",
    },
    "windows_x86_64": {
        "os_name": "nt",
        "sys_platform": "win32",
        "platform_system": "Windows",
        "platform_machine": "AMD64",
    },
}


def marker_env(platform, python_full_version):
    """Returns the PEP 508 environment for the platform and Python version."""
    major, minor, *_ = python_full_version.split(".")
    return (
        _COMMON
        | PLATFORMS[platform]
        | {
            "python_version": f"{major}.{minor}",
            "python_full_version": python_full_version,
            "implementation_version": python_full_version,
        }
    )
