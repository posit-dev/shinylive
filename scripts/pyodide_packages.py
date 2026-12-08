#!/usr/bin/env python3

import concurrent.futures
import functools
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterator, Literal, Optional, TypedDict, Union, cast

import pkginfo
import requirements
from packaging.utils import canonicalize_name
from packaging.version import Version
from typing_extensions import NotRequired

BUILD_DIR = "build"


top_dir = Path(__file__).resolve().parent.parent
package_source_dir = top_dir / "packages"
requirements_file = top_dir / "shinylive_requirements.json"
package_lock_file = top_dir / "shinylive_lock.json"

pyodide_dir = top_dir / "build" / "shinylive" / "pyodide"
# Downloaded packages are kept here and copied into pyodide_dir. `make ai-setup`
# makes downloads/ a link to a cache shared by every worktree.
download_cache_dir = top_dir / "downloads" / "pyodide-packages"
# Seconds a download may go without receiving data before it is retried.
DOWNLOAD_TIMEOUT = 60
DOWNLOAD_ATTEMPTS = 3
pyodide_lock_json_file = pyodide_dir / "pyodide-lock.json"

usage_info = f"""
This script is a tool to find the versions of htmltools, shiny, and their dependencies
that are needed to add to the base Pyodide distribution.

It proceeds in three steps:

1. It reads shinylive_requirements.json to find the set of packages that we want to add
   to pyodide. It finds all the dependencies for these packages, excluding packages that
   are already included in Pyodide, and writes a new shinylive_lock.json file.

2. It retrieves the packages listed in shinylive_lock.json, from local directories, and
   from PyPI.

3. It updates Pyodide's pyodide-lock.json file to include the new packages (the ones
   listed in shinylive_lock.json).

Note that the dependency resolution in step 1 is not very smart about versions. The
version for packages in shinylive_requirements.json can be either "latest" or a specific
version like "1.2.1", but not constraints like "<1.2.1". Also, if a package depends on a
constrained version of a package like "<1.2.1", then the constraint will be ignored for
the dependency when generating the lockfile. It will simply use the most recent version
for which there is a pure Python wheel.

Usage:
  pyodide_packages.py generate_lockfile
    Create/replace shinylive_lock.json file, based on shinylive_requirements.json.

  pyodide_packages.py update_lockfile_local
    Update shinylive_lock.json file, based on shinylive_requirements.json, but only with
    local packages (not those from PyPI). This should be run whenever the local package
    versions change.

  pyodide_packages.py retrieve_packages
    Gets packages listed in lockfile, from local sources and from PyPI. Saves packages
    to {os.path.relpath(pyodide_dir)}.

  pyodide_packages.py update_pyodide_pyodide_lock_json
    Modifies pyodide's package-lock.json to include Shiny-related packages. Modifies
    {os.path.relpath(pyodide_lock_json_file)}

  pyodide_packages.py check_packages
    Compares each package in shinylive_lock.json with its newest release on PyPI. Fails
    when a shiny-family package is behind; lists the other packages that are behind.

  pyodide_packages.py prune_unlisted_packages <dir>
    Deletes the wheels and zip archives in <dir>, a copy of the Pyodide directory,
    that its pyodide-lock.json does not list.
"""

# Packages that shouldn't be listed in "depends" in Pyodide's pyodide-lock.json file.
AVOID_DEPEND_PACKAGES = [
    "typing",
    "python",
    # The next two are dependencies for Shiny, but they cause problems.
    # contextvars causes "NameError: name 'asyncio' is not defined". Not sure why. It's
    # already present anyway, as a built-in package.
    "contextvars",
    # websockets isn't used by Shiny when running in the browser.
    "websockets",
    # ipykernel is needed by ipywidgets. We've created a mock for it.
    "ipykernel",
    # This brings in IPython and a lot of unneeded dependencies with compiled code.
    "widgetsnbextension",
]

# Some packages need extra dependencies to be installed or loaded. We'll specify
# these extra dependencies here so that users don't have to put them in
# requirements.txt.
EXTRA_DEPENDENCIES = {
    "pandas": [
        # Pandas doesn't list jinja2 as a hard depedency, but it is needed when
        # doing table styling.
        "jinja2",
    ],
    # palmerpenguins imports pkg_resources, which is part of setuptools.
    "palmerpenguins": ["setuptools"],
    # Pyodide 314's own starlette entry lists no dependencies, but it imports anyio.
    "starlette": ["anyio"],
}

# Some packages may have a circular dependency. For example, shiny (v1.5.0) depends on
# shinychat, and shinychat depends on shiny. Python is okay with this (as long
# as the imports aren't circular at runtime), but pyodide has trouble with it.
# This hack breaks the circularity by removing shiny from shinychat's dependencies,
# which is okay since shinylive will always come with shiny already installed.
OMIT_DEPENDENCIES = {
    "shinychat": ["shiny"],
}

# =============================================
# Data structures used in our shinylive_requirements.json
# =============================================
class RequirementsPackage(TypedDict):
    name: str
    source: Literal["local", "pypi"]
    version: Union[Literal["latest"], str]


# ====================================================
# Data structures used in our shinylive_lock.json
# ====================================================
class LockfileDependency(TypedDict):
    name: str
    specs: list[tuple[str, str]]
    # version: Union[str, None]
    # operator: Union[Literal["~=", "==", "!=", ">=", "<=", ">", "<"], None]


class LockfilePackageInfo(TypedDict):
    name: str
    version: str
    filename: str
    # The lockfile will store a sha256:null for local packages. This is because the
    # local packages builds may not be perfectly reproducible, so building on the dev
    # machine might result in one hash, while building on the production machine might
    # result in another.
    sha256: Optional[str]
    url: Optional[str]
    depends: list[LockfileDependency]
    imports: list[str]


# =============================================
# Data structures returned by PyPI's JSON API
# =============================================
class PypiUrlInfo(TypedDict):
    comment_text: str
    digests: dict[str, str]
    downloads: int
    filename: str
    has_sig: bool
    md5_digest: str
    packagetype: Literal["source", "bdist_wheel"]
    python_version: Union[str, None]
    requires_python: Union[str, None]
    size: int
    upload_time: str
    upload_time_iso_8601: str
    url: str
    yanked: bool
    yanked_reason: Union[str, None]


# It's not clear exactly which of these fields can be None -- these are based on
# observations of a few packages, but might not be exactly right.
class PypiPackageInfo(TypedDict):
    author: str
    author_email: str
    bugtrack_url: Union[str, None]
    classifiers: list[str]
    description: str
    description_content_type: Union[str, None]
    docs_url: Union[str, None]
    download_url: str
    downloads: dict[str, int]
    home_page: str
    keywords: str
    license: str
    maintainer: Union[str, None]
    maintainer_email: Union[str, None]
    name: str
    package_url: str
    platform: str
    project_url: str
    project_urls: dict[str, str]
    release_url: str
    requires_dist: Union[list[str], None]
    requires_python: Union[str, None]
    summary: str
    version: str
    yanked: bool
    yanked_reason: Union[str, None]


class PypiPackageMetadata(TypedDict):
    info: PypiPackageInfo
    last_serial: int
    releases: dict[str, list[PypiUrlInfo]]
    urls: list[PypiUrlInfo]
    vulnerabilities: list[object]


# =================================================
# Data structures used in pyodide/pyodide-lock.json
# =================================================
class PyodidePackageInfo(TypedDict):
    name: str
    version: str
    file_name: str
    install_dir: Literal["lib", "site"]
    sha256: str
    depends: list[str]
    imports: list[str]
    unvendored_tests: NotRequired[bool]


# The package information structure used by Pyodide's pyodide-lock.json.
class PyodidePackagesFile(TypedDict):
    info: dict[str, str]
    packages: dict[str, PyodidePackageInfo]


# =================================================
# Internal data structures
# =================================================
# This BasicPackageInfo type is used internally for package resolution.
class BasicPackageInfo(TypedDict):
    name: str
    depends: list[str]


# =============================================================================
# Functions for generating the lockfile from the requirements file.
# =============================================================================
def update_lockfile_local() -> None:
    """
    Update the lockfile with local packages only (none from PyPI). This is
    useful when the local package versions change. It will not recurse into
    dependencies.
    """
    print(
        f"Loading requirements package list from {os.path.relpath(requirements_file)}:"
    )
    with open(requirements_file) as f:
        required_packages: list[RequirementsPackage] = json.load(f)

    required_packages = [x for x in required_packages if x["source"] == "local"]

    print("  " + " ".join([x["name"] for x in required_packages]))

    required_package_info = _find_package_info_lockfile(required_packages)

    print(f"Updating {package_lock_file}")
    with open(package_lock_file) as f:
        lockfile_info: dict[str, LockfilePackageInfo] = json.load(f)

    lockfile_info.update(required_package_info)

    # If any dependencies in the lockfile_info are not in the union of {lockfile_info,
    # orig_pyodide_lock()["packages"]}, then we need to add them to the lockfile_info.
    # This can happen when a local package adds a new dependency.
    print("Searching for new dependencies")
    # basic_package_info is the union of lockfile_info and original pyodide packages.
    basic_package_info = _to_basic_package_info(lockfile_info)
    basic_package_info.update(_to_basic_package_info(orig_pyodide_lock()["packages"]))
    _recurse_dependencies_lockfile(lockfile_info, basic_package_info)

    print(f"Writing {package_lock_file}")
    with open(package_lock_file, "w") as f:
        json.dump(
            _mark_no_indent(lockfile_info, _is_lockfile_dependency),
            f,
            indent=2,
            cls=NoIndentEncoder,
        )


def generate_lockfile() -> None:
    print(
        f"Loading requirements package list from {os.path.relpath(requirements_file)}:"
    )
    with open(requirements_file) as f:
        required_packages: list[RequirementsPackage] = json.load(f)

    print("  " + " ".join([x["name"] for x in required_packages]))

    print("Finding dependencies...")
    required_package_info = _find_package_info_lockfile(required_packages)
    _recurse_dependencies_lockfile(required_package_info)
    print("All required packages and dependencies:")
    print("  " + " ".join(required_package_info.keys()))

    print(f"Writing {package_lock_file}")
    with open(package_lock_file, "w") as f:
        json.dump(
            _mark_no_indent(required_package_info, _is_lockfile_dependency),
            f,
            indent=2,
            cls=NoIndentEncoder,
        )


def _recurse_dependencies_lockfile(
    pkgs: dict[str, LockfilePackageInfo],
    pyodide_packages_info: dict[str, BasicPackageInfo] | None = None,
) -> None:
    """
    Recursively find all dependencies of the given packages. This will mutate the object
    passed in.
    """
    if pyodide_packages_info is None:
        pyodide_packages_info = _to_basic_package_info(orig_pyodide_lock()["packages"])

    i = 0
    while i < len(pkgs):
        pkg_info = pkgs[list(pkgs.keys())[i]]
        i += 1

        print(f"  {pkg_info['name']}:", end="")
        for dep in pkg_info["depends"]:
            # Pyodide looks packages up by their PEP 503 name, so that's the key we
            # use. Parents may spell a dependency as `foo_bar` or `Foo-Bar`.
            dep_name = canonicalize_name(dep["name"])
            print(" " + dep_name, end="")
            if dep_name in pkgs or dep_name in pyodide_packages_info:
                # We already have it, either in our extra packages, or in the original
                # set of pyodide packages. Do nothing.
                pass
            else:
                pkgs[dep_name] = _find_package_info_lockfile_one(
                    {
                        "name": dep_name,
                        "source": "pypi",
                        # TODO: Use version from dependencies
                        "version": "latest",
                    }
                )
        print("")


def _find_package_info_lockfile(
    pkgs: list[RequirementsPackage],
) -> dict[str, LockfilePackageInfo]:
    """
    Given a dict of RequirementsPackage objects, find package information that will be
    inserted into the package lock file. For PyPI packages, this involves fetching
    package metadata from PyPI.
    """
    res: dict[str, LockfilePackageInfo] = {}

    for pkg in pkgs:
        res[canonicalize_name(pkg["name"])] = _find_package_info_lockfile_one(pkg)
    return res


def _find_package_info_lockfile_one(
    pkg_info: RequirementsPackage,
) -> LockfilePackageInfo:
    """
    Given a RequirementsPackage object, find package information for it that will be
    inserted into the package lock file. For PyPI packages, this involves fetching
    package metadata from PyPI.
    """
    all_wheel_files = os.listdir(package_source_dir)
    all_wheel_files = [f for f in all_wheel_files if f.endswith(".whl")]

    if pkg_info["source"] == "local":
        wheel_file = [
            f for f in all_wheel_files if f.startswith(pkg_info["name"] + "-")
        ]
        if len(wheel_file) != 1:
            raise Exception(
                f"Expected exactly one wheel file for package {pkg_info['name']}, found {wheel_file}"
            )
        wheel_file = os.path.join(package_source_dir, wheel_file[0])
        return _get_local_wheel_info(wheel_file)

    elif pkg_info["source"] == "pypi":
        x = _get_pypi_package_info(pkg_info["name"], pkg_info["version"])
        return x

    else:
        raise Exception(f"Unknown source {pkg_info['source']}")


def _get_pypi_package_info(
    name: str, version: Union[Literal["latest"], str]
) -> LockfilePackageInfo:
    """
    Get the package info for a package from PyPI, and return it in our lockfile
    format.
    """

    (pkg_meta, wheel_url_info) = _find_pypi_meta_with_wheel(name, version)

    # Some packages have a different package name from the import (module) name.
    # "linkify-it-py" -> "linkify_it"
    # "python-multipart" -> "multipart"
    # There's no way to be certain of the import name from the package name, so it's
    # possible that in the future we'll need to special-case some packages.
    # https://stackoverflow.com/questions/11453866/given-the-name-of-a-python-package-what-is-the-name-of-the-module-to-import
    # Use PyPI's spelling of the name, not `name`: `name` may be the PEP 503 form, which
    # turns the dots in "ruamel.yaml" into dashes.
    pypi_name = pkg_meta["info"]["name"]
    import_name = pypi_name.removeprefix("python-").removesuffix("-py").replace("-", "_")

    return {
        "name": name,
        "version": pkg_meta["info"]["version"],
        "filename": wheel_url_info["filename"],
        "sha256": wheel_url_info["digests"]["sha256"],
        "url": wheel_url_info["url"],
        "depends": _filter_requires(pkg_meta["info"]["requires_dist"]),
        "imports": [import_name],
    }


# Memoize this function because there may be many duplicate requests for the same
# package and version combination.
@functools.cache
def _find_pypi_meta_with_wheel(
    name: str, version: Union[Literal["latest"], str]
) -> tuple[PypiPackageMetadata, PypiUrlInfo]:
    """
    Find the URL information for the wheel file for a package from PyPI. Returns a tuple
    with version number and the PyPI URL information.
    """
    if version == "latest":
        version = ""
    else:
        version = "/" + version

    pkg_meta: PypiPackageMetadata
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}{version}/json") as f:
            pkg_meta = cast(PypiPackageMetadata, json.load(f))
    except urllib.error.HTTPError as e:
        raise Exception(f"Error getting package info for {name} from PyPI: {e}")

    def url_info_is_wheel(x: PypiUrlInfo) -> bool:
        return x["packagetype"] == "bdist_wheel" and x["filename"].endswith(
            "py3-none-any.whl"
        )

    for url_info in pkg_meta["urls"]:
        if url_info_is_wheel(url_info):
            return (pkg_meta, url_info)

    # If we made it here, then we didn't find a wheel in the "urls" section. Iterate
    # backwards through the releases, and find the most recent one that has a wheel.
    all_versions = pkg_meta["releases"].keys()
    all_versions = sorted(all_versions, key=lambda v: Version(v), reverse=True)

    for v in all_versions:
        url_infos: list[PypiUrlInfo] = pkg_meta["releases"][v]
        for url_info in url_infos:
            if url_info_is_wheel(url_info):
                # Now that we've found the version with a wheel, call this function
                # again, but ask for that specific version.
                return _find_pypi_meta_with_wheel(name, v)

    raise Exception(f"No wheel URL found for {name} from PyPI")


def _get_local_wheel_info(file: str) -> LockfilePackageInfo:
    """
    Get package info from a local wheel file.
    """
    info: Any = pkginfo.Wheel(file)  # type: ignore
    res: LockfilePackageInfo = {
        "name": info.name,
        "version": info.version,
        "filename": os.path.basename(file),
        "sha256": None,
        "url": None,
        "depends": _filter_requires(info.requires_dist),
        "imports": [info.name],
    }
    # Note that it is possible for the imports field to differ from the package name
    # (and it is nontrivial to find the actual modules provided by a package). But for
    # the packages we're using from local wheels, that is not the case. If this changes
    # in the future, we can find a better.

    return res


# Given input like this:
# [
#   "mdurl~=0.1",
#   "h11 (>=0.8)",
#   "foo",
#   "typing_extensions>=3.7.4;python_version<'3.8'",
#   "psutil ; extra == \"benchmarking\"",
#   "coverage ; extra == \"testing\"",
#   "pytest ; extra == \"testing\"",
# ]
#
# Return this:
# ["mdurl", "h11", "foo"]
#
# It's a little dumb in that it ignores python_version, but it's sufficient for our use.
def _filter_requires(requires: Union[list[str], None]) -> list[LockfileDependency]:
    if requires is None:
        return []

    def _get_dep_info(dep_str: str) -> LockfileDependency:
        reqs = requirements.parse(dep_str)
        req = next(reqs)
        if next(reqs, None) is not None:
            raise Exception(f"More than one requirement in {dep_str}")

        return {
            "name": req.name,  # type: ignore
            # req.specs will be something [["!=", "0.17.2"], [">=", "0.17.1"]], but the
            # order is not consistent between runs. Sort it to make it consistent.
            "specs": sorted(req.specs),  # type: ignore - Due to a type bug in requirements package.
        }

    # Given a dependency string, return whether or not is should be used. This is a bit
    # crude, but it works for our purposes. This drops package descriptions with extras,
    # like "scikit-learn ; extra == 'all'" -- it actually drops any string with a
    # semicolon, _except_ if it contains 'platform_system == "Emscripten"'. (This is a
    # special case to work with mizani, which requires tzdata on Emscripten.)
    def _dep_filter(dep_str: str) -> bool:
        if re.search(";.*platform_system *== *['\"]Emscripten['\"]", dep_str):
            return True
        if re.search(";", dep_str):
            return False
        return True

    # Remove package descriptions with extras, like "scikit-learn ; extra == 'all'"
    res = filter(_dep_filter, requires)
    # Strip off version numbers: "python-dateutil (>=2.8.2)" => "python-dateutil"
    res = map(_get_dep_info, res)
    # Filter out packages that cause problems.
    res = filter(
        lambda x: canonicalize_name(x["name"]) not in AVOID_DEPEND_PACKAGES, res
    )
    return list(res)


def _to_basic_package_info(
    packages: dict[str, PyodidePackageInfo] | dict[str, LockfilePackageInfo]
) -> dict[str, BasicPackageInfo]:
    """
    Convert Pyodide package information to a simplified format.

    Args:
        packages (dict[str, PyodidePackageInfo]): Original package information from Pyodide lock file

    Returns:
        dict[str, BasicPackageInfo]: Simplified package information with name and depends
    """
    basic_info: dict[str, BasicPackageInfo] = {}
    for pkg_name, pkg_data in packages.items():
        depends = pkg_data["depends"]
        depends_str_list: list[str] = []
        for dep in depends:
            if isinstance(dep, str):
                depends_str_list.append(dep)
            else:
                depends_str_list.append(dep["name"])

        basic_info[canonicalize_name(pkg_name)] = {
            "name": pkg_name,
            "depends": depends_str_list,
        }
    return basic_info


# =============================================================================
# Functions for copying and downloading the wheel files.
# =============================================================================
def retrieve_packages():
    """
    Download packages listed in the lockfile, either from PyPI, or from local wheels, as
    specified in the lockfile.
    """
    with open(package_lock_file, "r") as f:
        packages: dict[str, LockfilePackageInfo] = json.load(f)

    print(f"Copying packages to {os.path.relpath(pyodide_dir)}")

    to_download: list[LockfilePackageInfo] = []
    for pkg_info in packages.values():
        destfile = os.path.join(pyodide_dir, pkg_info["filename"])

        if pkg_info["url"] is None:
            srcfile = os.path.join(package_source_dir, pkg_info["filename"])
            print("  Copying " + os.path.relpath(srcfile))
            shutil.copyfile(srcfile, destfile)
            _check_sha256(destfile, pkg_info)
        elif not (
            os.path.exists(destfile)
            and _sha256_file(destfile) == pkg_info["sha256"]
        ):
            to_download.append(pkg_info)

    # Downloads wait on the network, so run several at once.
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for pkg_info, cached in zip(
            to_download, pool.map(_fetch_cached, to_download)
        ):
            destfile = os.path.join(pyodide_dir, pkg_info["filename"])
            shutil.copyfile(cached, destfile)
            _check_sha256(destfile, pkg_info)


def _check_sha256(destfile: str, pkg_info: LockfilePackageInfo) -> None:
    if pkg_info["sha256"] is not None:
        sha256 = _sha256_file(destfile)
        if sha256 != pkg_info["sha256"]:
            raise Exception(
                f"SHA256 mismatch for {pkg_info['url']}.\n"
                + f"  Expected {pkg_info['sha256']}\n"
                + f"  Actual   {sha256}"
            )


def _fetch_cached(pkg_info: LockfilePackageInfo) -> Path:
    """The package's file in the download cache, downloaded first if it is
    missing or does not match the lockfile's SHA256."""
    cached = download_cache_dir / pkg_info["filename"]
    if cached.exists() and (
        pkg_info["sha256"] is None or _sha256_file(str(cached)) == pkg_info["sha256"]
    ):
        # Mark it as used, so `make ai-teardown` keeps it.
        cached.touch()
        return cached
    url = pkg_info["url"]
    assert url is not None
    print("  Downloading " + url)
    _download_to(url, cached)
    return cached


def _download_to(url: str, dest: Path) -> None:
    """Download `url` to `dest`. A stalled connection fails after
    DOWNLOAD_TIMEOUT seconds and is retried. The file is written under another
    name and renamed when complete, so `dest` is never a partial download, even
    when two builds share the cache."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.{os.getpid()}.{threading.get_ident()}.part")
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as response:
                with open(part, "wb") as f:
                    shutil.copyfileobj(response, f)
            part.replace(dest)
            return
        except OSError as e:  # URLError and timeouts are OSErrors
            part.unlink(missing_ok=True)
            if attempt == DOWNLOAD_ATTEMPTS:
                raise
            print(f"  {url}: {e}; retrying ({attempt}/{DOWNLOAD_ATTEMPTS})")


def _sha256_file(filename: str) -> str:
    with open(filename, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# ===================================================================================
# Functions for modifying the pyodide/pyodide-lock.json file with the extra packages.
# ===================================================================================
def update_pyodide_pyodide_lock_json():
    pyodide_packages = orig_pyodide_lock()

    print(
        f"Adding package information from {package_lock_file} into {pyodide_lock_json_file}"
    )

    with open(package_lock_file, "r") as f:
        lockfile_packages = cast(dict[str, LockfilePackageInfo], json.load(f))

    print("Adding packages to Pyodide packages:")
    for name, pkg_info in lockfile_packages.items():
        if name in pyodide_packages["packages"]:
            # Pyodide ships this package too. The lockfile's version replaces it.
            pyodide_version = pyodide_packages["packages"][name]["version"]
            print(f"  {name} (replaces Pyodide's {pyodide_version})")
        else:
            print(f"  {name}")
        p_pkg_info = _lockfile_to_pyodide_package_info(pkg_info)
        # If the sha256 is "", then that's a signal that this is a local file and we
        # need to compute the sha256 here.
        if p_pkg_info["sha256"] == "":
            p_pkg_info["sha256"] = _sha256_file(
                str(package_source_dir / p_pkg_info["file_name"])
            )
        pyodide_packages["packages"][name] = p_pkg_info

    print("Injecting extra dependencies")
    for name in EXTRA_DEPENDENCIES:
        pyodide_packages["packages"][name]["depends"].extend(EXTRA_DEPENDENCIES[name])

    print("Removing circular dependencies")
    for key, val in OMIT_DEPENDENCIES.items():
        depends = set(pyodide_packages["packages"][key]["depends"])
        pyodide_packages["packages"][key]["depends"] = list(depends.difference(val))

    _check_listed_files_exist(pyodide_packages)

    print("Writing pyodide/pyodide-lock.json")
    with open(pyodide_lock_json_file, "w") as f:
        json.dump(pyodide_packages, f)


# Pyodide loads this archive by name, not through pyodide-lock.json.
PYODIDE_STDLIB_ZIP = "python_stdlib.zip"


def prune_unlisted_packages(target_pyodide_dir: Path) -> None:
    """
    Delete the wheels and zip archives in a copy of the Pyodide directory that its
    pyodide-lock.json does not list, so they are not shipped. Pyodide only fetches
    files the lock lists, so nothing can load them. They are older versions of
    packages from earlier lock files, Pyodide's own copies of packages that
    shinylive_lock.json replaces, and shared libraries that Pyodide's tarball carries
    but its lock no longer names (such as an older libopenblas). Files that Pyodide
    lists, including its test wheels such as numpy_tests, stay, and so does
    python_stdlib.zip.

    Run this on a copy (the Makefile's `_shinylive` and `dist`), never on
    build/shinylive/pyodide: Pyodide's replaced wheels must stay there in case the
    replacement is later dropped from shinylive_requirements.json.
    """
    if target_pyodide_dir.resolve() == pyodide_dir.resolve():
        raise SystemExit(f"Prune a copy of {os.path.relpath(pyodide_dir)}, not the original.")
    with open(target_pyodide_dir / "pyodide-lock.json") as f:
        lock = cast(PyodidePackagesFile, json.load(f))
    listed = {pkg["file_name"] for pkg in lock["packages"].values()}
    listed.add(PYODIDE_STDLIB_ZIP)
    unlisted = sorted(
        f
        for pattern in ["*.whl", "*.zip"]
        for f in target_pyodide_dir.glob(pattern)
        if f.name not in listed
    )
    if unlisted:
        print(f"Removing files that {target_pyodide_dir}/pyodide-lock.json does not list:")
    for package in unlisted:
        print(f"  {package.name}")
        package.unlink()
        # Pyodide ships each wheel's metadata next to it, as `<wheel>.metadata`.
        package.with_name(package.name + ".metadata").unlink(missing_ok=True)


def _check_listed_files_exist(pyodide_packages: PyodidePackagesFile) -> None:
    """
    Fail if pyodide-lock.json would list a file that is not in the Pyodide directory.
    Pyodide would only find out at runtime, when an app fails to load the package.

    The usual cause: wheels for shinylive_lock.json have not been downloaded yet.
    """
    missing = sorted(
        pkg["file_name"]
        for pkg in pyodide_packages["packages"].values()
        # The Makefile does not unpack Pyodide's test archives. Keep this in sync
        # with the `tar --exclude` patterns in the Makefile's Pyodide rule.
        if not pkg["file_name"].endswith("-tests.zip")
        and not (pyodide_dir / pkg["file_name"]).exists()
    )
    if missing:
        raise SystemExit(
            "pyodide-lock.json lists files that are not in "
            + f"{os.path.relpath(pyodide_dir)}:\n  "
            + "\n  ".join(missing)
            + "\nIf they are in shinylive_lock.json, run `make retrieve_packages`."
            + "\nOtherwise they are Pyodide's own files; run `make clean && make all`"
            + " to unpack Pyodide again."
        )


def _lockfile_to_pyodide_package_info(pkg: LockfilePackageInfo) -> PyodidePackageInfo:
    """
    Given the information about a package from the lockfile, translate it to the format
    used by pyodide/pyodide-lock.json.
    """
    return {
        "name": pkg["name"],
        "version": pkg["version"],
        "file_name": pkg["filename"],
        "install_dir": "site",
        # If the sha256 is None, put a "" here.
        "sha256": pkg["sha256"] or "",
        # Pyodide waits on a dependency only when its name matches a lock key exactly,
        # and the keys are canonical names.
        "depends": [canonicalize_name(x["name"]) for x in pkg["depends"]],
        "imports": pkg["imports"],
    }


def orig_pyodide_lock() -> PyodidePackagesFile:
    """
    Read in the original Pyodide pyodide-lock.json from the Pyodide directory. If it
    doesn't already exist, this will make a copy, named pyodide-lock.orig.json. Then it
    will read in pyodide-lock.orig.json and return the "packages" field.
    """

    orig_pyodide_lock_json_file = os.path.join(
        os.path.dirname(pyodide_lock_json_file), "pyodide-lock.orig.json"
    )

    if not os.path.isfile(orig_pyodide_lock_json_file):
        print(
            f"{os.path.relpath(orig_pyodide_lock_json_file)} does not exist. "
            + f" Copying {os.path.relpath(pyodide_lock_json_file)} to {os.path.relpath(orig_pyodide_lock_json_file)}."
        )
        shutil.copy(pyodide_lock_json_file, orig_pyodide_lock_json_file)
    else:
        # Pyodide 0.28 dropped `info.version`, and what is left is the same across
        # patch releases. A pyodide-lock.json without shiny in it is a fresh one from
        # a newly unpacked Pyodide, so it replaces the saved copy. This assumes
        # Pyodide never ships shiny itself. An unreadable file raises rather than
        # replacing the saved copy, which may be the only clean one left.
        with open(pyodide_lock_json_file, "r") as f_new:
            new_packages = json.load(f_new).get("packages", {})
        if "shiny" not in new_packages:
            shutil.copy(pyodide_lock_json_file, orig_pyodide_lock_json_file)

    with open(orig_pyodide_lock_json_file, "r") as f:
        pyodide_packages_info = cast(PyodidePackagesFile, json.load(f))

    return pyodide_packages_info


# =============================================================================
# JSON encoding tools
# =============================================================================
# The purpose of this custom JSON encoder (and related functions) is to print some
# objects on a single line when ecoded to JSON. With the default JSON formatting,
# LockfileDependency objects use a lot of unnecessary vertical space, even though they
# can easily fit on one line.


def _is_lockfile_dependency(x: object):
    """
    Return True if the object is a LockfileDependency object.
    """
    return isinstance(x, dict) and set(x) == {"name", "specs"}  # type: ignore


def _mark_no_indent(x: Any, check_fn: Callable[[object], bool]) -> Any:
    """
    Traverse a tree-like sctructure with dicts, lists, and tuples, and mark some objects
    to not be indented when the object is JSON-formatted. The function `f` is called on
    each object, and if it returns true, then it is marked to not be indented.
    """
    if check_fn(x):
        return NoIndent(x)
    if isinstance(x, dict):
        return {k: _mark_no_indent(v, check_fn) for k, v in x.items()}  # type: ignore
    if isinstance(x, (list, tuple)):
        return [_mark_no_indent(y, check_fn) for y in x]  # type: ignore
    return x


class NoIndent(object):
    """
    Wrapper class to mark objects to be formatted without line wrapping and indentation.
    """

    def __init__(self, value: object):
        self.value = value


class NoIndentEncoder(json.JSONEncoder):
    """
    A JSON encoder that does not indent objects that are wrapped with the NoIndent
    class.

    To be used with mark_no_indent().
    """

    # For each object to be encoded: First, the default() method is called on it, if the
    # JSONEncoder doesn't already know how to encode it. (default() won't be called for
    # things like numbers, strings, lists, dicts, etc; only for things like custom
    # objects.) In this phase, we look for NoIndent objects, replace them with a string
    # with format like "@@123@@", and store the object in a dictionary.
    #
    # Then, the iterencode() method is called on the object. At this point, we replace
    # the string with a JSON-encoding of the original object, but this JSON does not
    # have any indentation or line-wrapping.
    def __init__(self, **kwargs: object):
        self._obj_registry: dict[int, object] = {}
        self._id_counter = 0

        # Keyword arguments to ignore when encoding NoIndent wrapped values.
        ignore = {"cls", "indent"}

        # Save copy of any keyword argument values needed for use here.
        self._kwargs = {k: v for k, v in kwargs.items() if k not in ignore}
        super(NoIndentEncoder, self).__init__(
            **kwargs  # pyright: ignore[reportArgumentType]
        )

    def default(self, o: object) -> object:
        if isinstance(o, NoIndent):
            obj_id = self._id_counter
            self._id_counter += 1
            self._obj_registry[obj_id] = o
            return f"@@{obj_id}@@"
        else:
            return super(NoIndentEncoder, self).default(o)

    def iterencode(
        self, o: object, _one_shot: bool = False, **kwargs: object
    ) -> Iterator[str]:
        regex = re.compile("@@(\\d+)@@")

        # Replace any marked-up NoIndent wrapped values in the JSON repr
        # with the json.dumps() of the corresponding wrapped Python object.
        for encoded in super(NoIndentEncoder, self).iterencode(
            o, _one_shot=_one_shot, **kwargs
        ):
            match = regex.search(encoded)
            if match:
                obj_id = match.group(1)
                no_indent_obj = cast(NoIndent, self._obj_registry[int(obj_id)])
                json_repr = json.dumps(
                    no_indent_obj.value,
                    **self._kwargs,  # pyright: ignore[reportArgumentType]
                )
                # Replace the matched id string with json formatted representation
                # of the corresponding Python object.
                # "@@123@@" -> {"name": "shiny", "specs": [[">=", "0.2.0.9004"]]}
                encoded = encoded.replace(f'"@@{obj_id}@@"', json_repr)

            yield encoded


# ===================================================================================
# Checking bundled packages against PyPI
# ===================================================================================
# Released together with py-shiny, so a release should bundle the newest of each.
SHINY_FAMILY = ["shiny", "htmltools", "shinyswatch", "shinywidgets", "faicons", "shinychat"]


def _pypi_latest_version(name: str) -> str:
    with urllib.request.urlopen(
        f"https://pypi.org/pypi/{name}/json", timeout=DOWNLOAD_TIMEOUT
    ) as response:
        return json.load(response)["info"]["version"]


def check_packages(latest: Callable[[str], str] = _pypi_latest_version) -> bool:
    """Print each bundled package next to its newest PyPI release. Returns False
    when a shiny-family package is behind. Others are listed but do not fail:
    some cannot move until Pyodide ships newer dependencies."""
    with open(package_lock_file) as f:
        packages: dict[str, LockfilePackageInfo] = json.load(f)

    ok = True
    print(f"{'package':<22} {'bundled':<22} {'pypi':<12} status")
    for name in sorted(packages, key=lambda n: (n not in SHINY_FAMILY, n)):
        pkg = packages[name]
        # libsass is a Pyodide build from gadenbuie/libsass-python, not PyPI.
        if pkg["url"] is None and name != "shiny":
            continue
        newest = latest(name)
        bundled = Version(pkg["version"])
        if bundled >= Version(newest):
            status = "ok"
        elif name in SHINY_FAMILY:
            status = "BEHIND"
            ok = False
        else:
            status = "behind"
        print(f"{name:<22} {pkg['version']:<22} {newest:<12} {status}")
    if not ok:
        print("\nA shiny-family package is behind its newest PyPI release.")
    return ok


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(usage_info)
        sys.exit(1)

    if sys.argv[1] == "generate_lockfile":
        generate_lockfile()

    elif sys.argv[1] == "update_lockfile_local":
        update_lockfile_local()

    elif sys.argv[1] == "retrieve_packages":
        retrieve_packages()

    elif sys.argv[1] == "update_pyodide_lock_json":
        update_pyodide_pyodide_lock_json()

    elif sys.argv[1] == "check_packages":
        sys.exit(0 if check_packages() else 1)

    elif sys.argv[1] == "prune_unlisted_packages" and len(sys.argv) == 3:
        prune_unlisted_packages(Path(sys.argv[2]))

    else:
        print(usage_info)
        sys.exit(1)
