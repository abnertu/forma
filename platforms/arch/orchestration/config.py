"""The JSON configuration that package.nix gives to arch-switch."""

from __future__ import annotations

from typing import TypedDict


class Adapter(TypedDict):
    adapter: str
    manifest: str


class Group(TypedDict):
    """A resource group of the engine; `declared` is false when it is empty."""

    name: str
    label: str
    declared: bool
    notReady: str


class Extension(TypedDict):
    """A feature or machine adapter: platforms/arch/module.nix."""

    name: str
    label: str
    requires: list[str]
    notReady: str
    purge: bool


class Patched(TypedDict):
    """A native package that arch-switch builds from a rendered PKGBUILD."""

    name: str
    version: str
    # The store name of the patched source, which the package installs.
    marker: str
    pkgbuild: str
    # The command whose `--version` proves the build.
    program: str
    # The user unit that runs the package and restarts after the install.
    unit: str | None
    # The switch that turns the build off, for the hint of checkhealth.
    option: str


class AurEntry(TypedDict):
    """The aur.lock entry of a declared AUR package, with its hold state."""

    base: str
    commit: str
    version: str
    maintainer: str | None
    hold: bool


class Config(TypedDict):
    fsRoot: str
    nativeBin: str
    adapterPython: str
    adapters: dict[str, Adapter]
    groups: list[Group]
    extensions: list[Extension]
    lizardbyteConf: str
    curl: str
    tar: str
    expectedUser: str
    pacman: list[str]
    lizardbyte: list[str]
    aur: list[str]
    hold: list[str]
    patched: list[Patched]
    userServices: list[str]
    # The locked Arch Linux Archive date, or None to follow the mirrors.
    snapshot: str | None
    # The aur.lock entry of each declared AUR package that has one.
    aurLock: dict[str, AurEntry]
    # The makepkg lines that wrap the download agents with this generation's
    # makepkg_download.py.
    makepkgAgents: str
    # The name of the makepkg.conf.d drop-in that holds the lines of the last
    # deployed generation, for other makepkg runs.
    makepkgDropin: str
    # The seconds between two renewals of the sudo timestamp in a deployment.
    sudoRefresh: float
