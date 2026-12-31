# Firewall

Forma generates one nftables table, `inet nix-config`, and loads it with one unit. Arch and NixOS load the same ruleset. Other tables stay, such as those of Tailscale, Podman, libvirt and NetworkManager.

The table denies incoming and forwarded traffic and allows outgoing traffic, except where the options below allow it.

## Options

The [option reference](reference/options.md#networkingfirewallenable) describes each `networking.firewall` option.
`enable = false` withdraws the unit and the table.

A name that ends in `*` matches each interface with that prefix. A rule that two declarations name loads once. A rule with a subnet or address matches its address family only. A rule without one matches IPv4 and IPv6.

```nix
networking.firewall = {
  rules = [ { protocol = "tcp"; fromPort = 8080; } ];
  interfaceRules = [
    { interface = "eth1"; protocol = "tcp"; fromPort = 9100; from = "192.168.1.0/24"; }
  ];
};
```

## Feature rules

| Feature | Rules |
| --- | --- |
| SSH | The port of `services.ssh.remote`, over TCP. |
| Tailscale | `tailscale0` is a trusted interface. The firewall accepts the Tailscale UDP listener on all interfaces. |
| Virtualization | DHCP, DHCPv6 and DNS input from `podman*` and `virbr*`. Forwarding from and to these bridges. |
| Hotspot | DHCP input on the AP interface. DNS input from the AP subnet. Forwarding from the AP to the uplink. |

`services.tailscale.port` sets the daemon and firewall port. The default is `41641`.
Set `services.tailscale.openFirewall = false` to withdraw the automatic UDP rule.
If you override the native listener, set `services.tailscale.port` to match it or turn off automatic opening.
tailscaled writes its own rules to nftables.

On Arch, Forma writes the port and firewall mode to `/etc/default/tailscaled`. A change of this file restarts tailscaled once, as the switch does on NixOS. The restart can cut a session over Tailscale. Rerun `forma switch` when the session drops.

## Ruleset

`/etc/nix-config-firewall.nft` holds the ruleset. It replaces the table in one transaction. A second load changes nothing.

- `input`: drop invalid packets. Accept established traffic, loopback and the UFW default ICMP, ICMPv6, DHCP client, mDNS and UPnP packets. Then accept trusted interfaces and declared rules. Drop broadcast and multicast without a log line. Log and drop the rest.
- `forward`: drop invalid packets. Accept established traffic, published container ports (`ct status dnat`) and the UFW default ICMP and ICMPv6 types. Then accept trusted interfaces and declared forward rules. Log and drop the rest.
- `output`: accept.

The feature also sets the kernel settings of UFW's `sysctl.conf` as defaults, such as `rp_filter = 1` and `accept_redirects = 0`.

## Units

`nix-config-firewall.service` loads the table before `network-pre.target`. A ruleset change reloads the table in one transaction. The table never goes away during a change. On Arch, a new or renamed unit that runs before `network-pre.target` starts before the withdrawals. Stop or withdrawal removes the table.

When that new unit does not start, the deployment stops:

- Beside a running filter that the deployment withdraws, the old filter stays. The new unit is disabled, and its fallback table goes away. The next deployment tries again.
- Without such a filter, as on a first installation, the new unit stays enabled and its fallback table stays loaded.

When the ruleset does not load, `nix-config-firewall-fallback.service` loads a fallback table. It accepts loopback and established traffic and drops all other input and forwarding. The next successful start of `nix-config-firewall.service` replaces it.

On Arch, `nix-config-ufw-disable.service` runs `ufw disable` at each boot after the table loads. Forma never enables UFW again. The deployment stops while `nftables.service` is enabled or active, because `/etc/nftables.conf` flushes each table.

After `forma uninstall`, or a withdrawal of the firewall, the host has no packet filter. Run `sudo ufw enable` or load another filter at once.

On NixOS, the platform sets `networking.firewall.enable = false`. Evaluation fails when `nixosModules` set `networking.nftables.enable`.

## Logging

Refused new connections go to the kernel log, at most 5 each minute with a burst of 10. The prefixes are `[nix-config in] ` and `[nix-config fwd] `.

```bash
journalctl -k --grep 'nix-config (in|fwd)'
```

## Troubleshooting

Show the loaded table:

```bash
sudo nft list table inet nix-config
```

Trace one packet through each table. Add a trace rule in a separate table, then remove the table:

```bash
sudo nft add table inet trace
sudo nft 'add chain inet trace pre { type filter hook prerouting priority -350; }'
sudo nft add rule inet trace pre tcp dport 8080 meta nftrace set 1
sudo nft monitor trace
sudo nft delete table inet trace
```

A failed unit shows in `forma checkhealth`. Read its log with `journalctl -u nix-config-firewall.service`.
