"""The reader of a `.SRCINFO`: sources, checksums, version and dependencies."""

from __future__ import annotations

import re
from typing import NamedTuple

ARCH = "x86_64"
# The `.SRCINFO` fields that the review flags, the lock version and the
# dependency download read, with their `_<arch>` forms.
SRCINFO_FIELDS = re.compile(
    r"(?:source|depends|makedepends|checkdepends"
    r"|(?:ck|md5|sha1|sha224|sha256|sha384|sha512|b2)sums)(?:_\w+)?"
    r"|pkgver|pkgrel|epoch|install|validpgpkeys"
)
# The checksum arrays of makepkg that Forma verifies, in the order it picks
# one, with their hashlib names: b2sum prints the 64-byte BLAKE2b digest.
CHECKSUMS = {
    "sha512": "sha512",
    "b2": "blake2b",
    "sha384": "sha384",
    "sha256": "sha256",
    "sha224": "sha224",
    "sha1": "sha1",
    "md5": "md5",
}
# makepkg's VCS protocols: their sources are clones, never verifiable files.
VCS_PROTOCOLS = frozenset({"bzr", "fossil", "git", "hg", "svn"})


class Source(NamedTuple):
    """A verifiable source of a `.SRCINFO`: its file name in SRCDEST, the
    hashlib name of its checksum, and the checksum in lowercase."""

    name: str
    hasher: str
    checksum: str


def srcinfo_sections(
    text: str,
) -> tuple[dict[str, list[str]], dict[str, dict[str, list[str]]]]:
    """The base fields of a `.SRCINFO`, and the fields of each pkgname.

    An empty value, such as `depends = ` in a pkgname section, is an
    override of its own and stays as an empty string.
    """
    base: dict[str, list[str]] = {}
    packages: dict[str, dict[str, list[str]]] = {}
    section = base
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or not key or key.startswith("#"):
            continue

        if key == "pkgname":
            section = packages.setdefault(value, {})
            continue

        section.setdefault(key, []).append(value)

    return base, packages


def srcinfo_sources(text: str) -> list[Source]:
    """The verifiable sources of a `.SRCINFO`, in `source`, then `source_<arch>`.

    A source is verifiable when its URL has `://` without a VCS protocol, the
    part before the first `+` as makepkg's get_protocol reads it, and
    an array of CHECKSUMS holds an entry other than SKIP at its index. A
    checksum array shorter than its source array makes no source verifiable:
    makepkg refuses that build. The name follows makepkg's get_filename.
    """
    base, _ = srcinfo_sections(text)
    found: list[Source] = []
    for suffix in ("", f"_{ARCH}"):
        entries = base.get(f"source{suffix}", [])
        arrays = {
            algorithm: base.get(f"{algorithm}sums{suffix}", [])
            for algorithm in (*CHECKSUMS, "ck")
        }
        if any(array and len(array) < len(entries) for array in arrays.values()):
            return []

        for index, entry in enumerate(entries):
            name, separator, url = entry.partition("::")
            if not separator:
                name, url = entry.rpartition("/")[2], entry

            protocol, separator, _ = url.partition("://")
            if not separator or protocol.partition("+")[0] in VCS_PROTOCOLS:
                continue

            for algorithm, hasher in CHECKSUMS.items():
                array = arrays[algorithm]
                if array and array[index] != "SKIP":
                    found.append(Source(name, hasher, array[index].lower()))
                    break

    return found


def srcinfo_differences(committed: str, generated: str) -> list[str]:
    """The fields of `SRCINFO_FIELDS` that differ between two `.SRCINFO` texts.

    Each section compares on its own, each field as an ordered list. Other
    fields, such as `pkgdesc`, and the order of the keys may differ: another
    makepkg version prints them in another way.
    """
    one, two = srcinfo_sections(committed), srcinfo_sections(generated)
    found: list[str] = []
    if list(one[1]) != list(two[1]):
        found.append("pkgname")

    names = dict.fromkeys([*one[1], *two[1]])
    pairs = [(one[0], two[0])] + [(one[1].get(n, {}), two[1].get(n, {})) for n in names]
    for first, second in pairs:
        for key in dict.fromkeys([*first, *second]):
            if (
                SRCINFO_FIELDS.fullmatch(key)
                and first.get(key) != second.get(key)
                and key not in found
            ):
                found.append(key)

    return found


def srcinfo_version(text: str) -> str:
    """The full version that a `.SRCINFO` builds: [epoch:]pkgver-pkgrel."""
    base, _ = srcinfo_sections(text)
    epoch = base.get("epoch", [""])[0]

    return f"{epoch + ':' if epoch else ''}{base['pkgver'][0]}-{base['pkgrel'][0]}"


def srcinfo_dependencies(text: str, names: list[str]) -> list[str]:
    """What makepkg --syncdeps installs to build and run `names`."""
    base, packages = srcinfo_sections(text)
    found: list[str] = []
    for key in ("depends", "makedepends", "checkdepends"):
        for field in (key, f"{key}_{ARCH}"):
            found += base.get(field, [])
            if key == "depends":
                for name in names:
                    found += packages.get(name, {}).get(field, [])

    return [name for name in dict.fromkeys(found) if name]
