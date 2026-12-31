"""The names that Forma gives to its records on a host."""

from __future__ import annotations

from host_engine.resources import Owner

FORMA = Owner(
    state="/var/lib/nix-config/arch",
    name="Forma",
    forget="forma forget",
    marker="nix-config",
    # Units that carry the deploying session.
    session_units=frozenset({"NetworkManager.service", "tailscaled.service"}),
)
