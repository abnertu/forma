"""The AUR packages: fetch, review and build of each locked commit."""

from __future__ import annotations

import hashlib
import os
import shlex
import shutil
import stat
import subprocess
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from limited import EXPIRED, decoded, limited_run

from .packages import Packages
from .srcinfo import (
    Source,
    srcinfo_dependencies,
    srcinfo_differences,
    srcinfo_sources,
    srcinfo_version,
)
from .terminal import Failure

# Where arch-switch fetches a locked AUR commit: the AUR, else its GitHub mirror.
AUR_SOURCES = (
    "https://aur.archlinux.org/{base}.git",
    "https://github.com/archlinux/aur.git",
)
# The seconds for one Git command on an AUR clone, and for the generation of
# one .SRCINFO. Only a server that stopped answering, or a PKGBUILD that
# blocks, takes this long.
AUR_GIT_LIMIT = 300
SRCINFO_LIMIT = 60
# The directory under the XDG cache home that holds Forma's builds.
CACHE = "forma"
# The native package builds: their PATH, package file suffix and architecture.
NATIVE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/bin"
PKGEXT = ".pkg.tar.zst"
# The core adapter's pending markers (core/receipts.py STATE), and the
# marker of a queued AUR build (core/packages.py AUR_ACTION).
STATE = "var/lib/nix-config/arch"
AUR_MARKER = "aurbuild-{name}.pending"


class Aur(Packages):
    """The steps for AUR packages."""

    def queued(self, name: str) -> bool:
        """Whether core marked the AUR package `name` for a build."""
        return aur_marker(self.root, name).exists()

    def aur_queue(self) -> dict[str, str]:
        """The base and locked commit of each AUR build that core marked."""
        lock = self.config["aurLock"]

        return {
            lock[name]["base"]: lock[name]["commit"]
            for name in sorted(lock)
            if self.queued(name)
        }

    def git(self, clone: Path, *args: str) -> subprocess.CompletedProcess[str]:
        """Run Git on an AUR clone, for at most `AUR_GIT_LIMIT` seconds."""
        command = [str(self.bin / "git"), "-C", str(clone), *args]
        with self.progress.external_output():
            return decoded(limited_run(command, AUR_GIT_LIMIT))

    def fetch_commit(self, base: str, commit: str) -> str:
        """Fetch the locked commit of `base` by id; return its `.SRCINFO` text.

        Stop when no server has the commit, or when its version is not the
        locked one. A server that does not answer gets one fetch in each run.
        """
        clone = aur_clones() / base
        clone.mkdir(parents=True, exist_ok=True)
        if self.git(clone, "cat-file", "-e", f"{commit}^{{commit}}").returncode != 0:
            if self.git(clone, "init", "--quiet", "--bare").returncode != 0:
                raise Failure(f"cannot create the AUR clone of {base} in {clone}")

            errors: list[str] = []
            for url in AUR_SOURCES:
                server = "{0.scheme}://{0.netloc}".format(urlsplit(url))
                if server in self.unanswered:
                    errors.append(f"{server} did not answer an earlier fetch")
                    continue

                fetched = self.git(
                    clone,
                    "fetch",
                    "--quiet",
                    "--no-tags",
                    url.format(base=base),
                    commit,
                )
                if fetched.returncode == 0:
                    break

                errors.append(fetched.stderr.strip())
                if fetched.returncode == EXPIRED:
                    self.unanswered.add(server)
                    line = f"{server} does not answer; this run does not ask it again"
                    self.say(self.styled(line, "-"), error=True)
            else:
                self.report(f"AUR fetch error for {base}", "\n".join(errors))
                raise Failure(f"no AUR server has commit {commit} of {base}")

        shown = self.git(clone, "show", f"{commit}:.SRCINFO")
        if shown.returncode != 0:
            raise Failure(f"commit {commit} of {base} has no .SRCINFO")

        try:
            version = srcinfo_version(shown.stdout)
        except (KeyError, IndexError):
            raise Failure(
                f"the .SRCINFO of {base} at {commit} names no version"
            ) from None

        locked = {
            entry["version"]
            for entry in self.config["aurLock"].values()
            if entry["base"] == base
        }
        if version not in locked:
            raise Failure(
                f"commit {commit} of {base} builds {version}, not the locked "
                + ", ".join(sorted(locked))
            )

        return shown.stdout

    def check_srcinfo(self, base: str, commit: str, srcinfo: str) -> None:
        """Stop when the PKGBUILD of the commit does not generate its `.SRCINFO`,
        or when a verifiable source has no file name in the source cache.

        The flags of the review, the locked version and the dependency
        download read `.SRCINFO`; the build reads the PKGBUILD.
        """
        for named in srcinfo_sources(srcinfo):
            if not file_name(named.name):
                raise Failure(
                    f"the AUR package {base} at {commit[:12]} names the source "
                    f'"{named.name}", which is not one file name in its source '
                    "directory; forma upgrade system stops"
                )

        cache = aur_cache()
        cache.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f"build-{base}-", dir=cache))
        try:
            source = self.export(base, commit, work)
            with self.progress.external_output():
                generated = decoded(
                    limited_run(
                        [
                            str(self.bin / "makepkg"),
                            "--config",
                            str(self.makepkg_config()),
                            "--printsrcinfo",
                        ],
                        SRCINFO_LIMIT,
                        cwd=source,
                        env=makepkg_environment(work),
                    )
                )
        finally:
            remove_tree(work)

        if generated.returncode != 0:
            # Keep both streams: makepkg prints some errors to stdout.
            self.report(
                f"makepkg --printsrcinfo error for {base}",
                "\n".join(
                    text.rstrip("\n")
                    for text in (generated.stdout, generated.stderr)
                    if text.strip()
                ),
            )
            raise Failure(
                f"makepkg --printsrcinfo failed for the AUR package {base} at "
                f"{commit[:12]}; forma upgrade system stops"
            )

        fields = srcinfo_differences(srcinfo, generated.stdout)
        if fields:
            raise Failure(
                f"the PKGBUILD of the AUR package {base} at {commit[:12]} does not "
                f"generate its .SRCINFO: {', '.join(fields)}; forma upgrade system stops"
            )

    def build_aur(self, queue: dict[str, str], sources: dict[str, str]) -> None:
        """Build each queued base, then install the declared packages in one transaction.

        A failed build installs no AUR package; the build directories go either way.
        """
        lock = self.config["aurLock"]
        cache = aur_cache()
        cache.mkdir(parents=True, exist_ok=True)
        # A run that was killed leaves its build directories behind.
        for leftover in cache.glob("build-*"):
            remove_tree(leftover)

        works: list[Path] = []
        try:
            files: list[str] = []
            for base, commit in queue.items():
                names = sorted(n for n, e in lock.items() if e["base"] == base)
                work = Path(tempfile.mkdtemp(prefix=f"build-{base}-", dir=cache))
                works.append(work)
                self.build_base(base, commit, names, sources[base], work)
                # A held, installed sibling that core did not queue stays.
                for name in (n for n in names if self.queued(n)):
                    # A PKGBUILD may set its own PKGEXT, so any package suffix counts.
                    built = sorted(
                        (work / "out").glob(
                            f"{name}-{lock[name]['version']}-*.pkg.tar*"
                        )
                    )
                    if not built:
                        raise Failure(f"the AUR build of {base} made no {name} package")

                    files.append(str(built[0]))

            self.validate_sudo()
            self.root_command("pacman", "--upgrade", "--noconfirm", *files)
            self.require("core", "aurrecord")
        finally:
            for work in works:
                remove_tree(work)

    def build_base(
        self, base: str, commit: str, names: list[str], srcinfo: str, work: Path
    ) -> None:
        """Export the locked commit of `base` and build it with makepkg."""
        source = self.export(base, commit, work)
        # With a locked date, the archive serves the dependencies that
        # makepkg installs; download them first, as for the transaction.
        if self.config["snapshot"] is not None:
            needed = srcinfo_dependencies(srcinfo, names)
            if needed:
                result = self.native(
                    "pacman", "-T", "--", *needed, capture=True, check=False
                )
                missing = result.stdout.split() if result.returncode == 127 else []
                if missing:
                    self.download(["--sync", "--needed", "--noconfirm", "--", *missing])

        sources = self.source_cache(base, commit, srcinfo)
        self.validate_sudo()
        # The configuration applies it unless the system files set SRCDEST.
        environment = makepkg_environment(work) | {"FORMA_SRCDEST": str(sources)}
        with self.progress.external_output():
            built = subprocess.run(
                [
                    str(self.bin / "makepkg"),
                    "--config",
                    str(self.makepkg_config()),
                    "--syncdeps",
                    "--rmdeps",
                    "--noconfirm",
                ],
                cwd=source,
                env=environment,
                check=False,
            )

        if built.returncode != 0:
            raise Failure(f"the AUR package {base} did not build")

    def source_cache(self, base: str, commit: str, srcinfo: str) -> Path:
        """The source cache of `commit` of `base`, without the other commits of
        `base` and without partial downloads of an earlier run.

        A verifiable source of the `.SRCINFO` text `srcinfo` stays only when
        its content matches its checksum. A matching file in the directory of
        another commit moves in before that directory goes.
        """
        sources = aur_sources() / base / commit
        expected: dict[str, list[Source]] = {}
        for named in srcinfo_sources(srcinfo):
            if file_name(named.name):
                expected.setdefault(named.name, []).append(named)

        try:
            sources.mkdir(parents=True, exist_ok=True)
            for partial in sources.glob("*.part"):
                partial.unlink()

            for name, checks in expected.items():
                path = sources / name
                if regular_file(path) and not verified(path, checks):
                    path.unlink()

            for entry in sources.parent.iterdir():
                if entry.name == commit:
                    continue

                if entry.is_dir() and not entry.is_symlink():
                    move_verified(entry, sources, expected)
                    remove_tree(entry)
                else:
                    entry.unlink()
        except OSError as error:
            raise Failure(
                f"cannot prepare the source directory {sources} of the AUR "
                f"package {base}: {error.strerror}; forma upgrade system stops"
            ) from None

        return sources

    def export(self, base: str, commit: str, work: Path) -> Path:
        """Unpack `commit` of `base` into `work/source`; return that directory."""
        clone = aur_clones() / base
        archive = work / "source.tar"
        if self.git(clone, "archive", f"--output={archive}", commit).returncode != 0:
            raise Failure(f"cannot export commit {commit} of {base}")

        source = work / "source"
        try:
            with tarfile.open(archive) as tar:
                tar.extractall(source, filter="data")
        except (tarfile.TarError, OSError) as error:
            raise Failure(f"cannot unpack commit {commit} of {base}: {error}") from None

        archive.unlink()

        return source

    def makepkg_config(self) -> Path:
        """The system makepkg configuration with the debug option off, the
        curl download agents wrapped by this generation's makepkg_download.py,
        and the source cache of `FORMA_SRCDEST` where the system files set no
        SRCDEST. The deployed drop-in names the program of the last deployed
        generation, so the build skips it.

        A debug package is no declaration, so its withdrawal would never
        remove it, and its build costs time on every update.
        """
        config = self.work / "makepkg.conf"
        if not config.exists():
            etc = self.root / "etc"
            dropin = shlex.quote(self.config["makepkgDropin"])
            config.write_text(
                f"source {shlex.quote(str(etc / 'makepkg.conf'))}\n"
                f"for file in {shlex.quote(str(etc / 'makepkg.conf.d'))}/*.conf; do\n"
                f'  [[ ${{file##*/}} != {dropin} && -r $file ]] && source "$file"\n'
                "done\n"
                "OPTIONS+=('!debug')\n"
                f"source {shlex.quote(self.config['makepkgAgents'])}\n"
                "[[ -v SRCDEST || ! -v FORMA_SRCDEST ]]"
                " || SRCDEST=$FORMA_SRCDEST\n"
            )

        return config


def file_name(name: str) -> bool:
    """Whether `name` is one path component, so it stays in its directory."""
    return name not in ("", ".", "..") and "/" not in name


def regular_file(path: Path) -> bool:
    """Whether `path` is a regular file; a symbolic link is not."""
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except FileNotFoundError:
        return False


def move_verified(
    directory: Path, target: Path, expected: dict[str, list[Source]]
) -> None:
    """Move each file of `expected` from `directory` into `target` when it
    matches its checksums and `target` has no entry of its name."""
    for name, checks in expected.items():
        cached = directory / name
        if (
            regular_file(cached)
            and not os.path.lexists(target / name)
            and verified(cached, checks)
        ):
            cached.rename(target / name)


def verified(path: Path, sources: list[Source]) -> bool:
    """Whether the content of `path` matches the checksum of each source."""
    for source in sources:
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, source.hasher).hexdigest()

        if digest != source.checksum:
            return False

    return True


def aur_marker(root: Path, name: str) -> Path:
    """The marker that core writes under `root` to queue the AUR build of `name`."""
    return root / STATE / AUR_MARKER.format(name=name)


def makepkg_environment(work: Path) -> dict[str, str]:
    """The clean environment of a native package build in `work`.

    It overrides any makepkg configuration of the user, and no tool or flag
    of a Nix profile or shell reaches the build.
    """
    return {
        "PATH": NATIVE_PATH,
        "HOME": str(Path.home()),
        "USER": os.environ.get("USER", ""),
        "LANG": "C.UTF-8",
        "TERM": os.environ.get("TERM", "dumb"),
        "BUILDDIR": str(work / "build"),
        "PKGDEST": str(work / "out"),
        "PKGEXT": PKGEXT,
    }


def cache_home() -> Path:
    """Forma's cache directory under the XDG cache home."""
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")

    return Path(base) / CACHE


def aur_cache() -> Path:
    """Where the AUR clones and builds live, as `forma upgrade aur` keeps them."""
    return cache_home() / "aur"


def aur_clones() -> Path:
    """The bare clone of each AUR base, shared with `forma upgrade aur`."""
    return aur_cache() / "clones"


def aur_sources() -> Path:
    """The source cache of each AUR base, by locked commit."""
    return aur_cache() / "sources"


def remove_tree(path: Path) -> None:
    """Remove a build directory, including read-only copies of store files."""

    def writable(
        function: Callable[[str], object], target: str, _: BaseException
    ) -> None:
        os.chmod(target, 0o700)
        function(target)

    if path.exists():
        shutil.rmtree(path, onexc=writable)
