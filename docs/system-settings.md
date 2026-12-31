# System settings

The system adapter owns the locale, console, hostname and hotspot. The core adapter owns the time zone link, the systemd drop-ins and the remaining native resources. Their manifests, which Nix generates, define both the deployment and the uninstall. Home Manager does not own these `/etc` files.

| Options | Native resources |
| --- | --- |
| `i18n`, `time`, `console` | Locale, the link `/etc/localtime`, keymap and font |
| `networking.hostname`, `networking.hotspot` | Hostname and an existing NetworkManager AP |
| `services.timesyncd`, `services.journald`, `services.logind`, `services.fstrim`, `services.powerpanel` | Native settings, service state and UPS configuration |

Preflight checks files, ownership, commands and units before mutations. Missing interfaces or resources, conflicting providers and failed queries stop the core stage. Before the first adoption, inspect current ownership from a local session that permits recovery. Examine networking, time sync, storage discard and console settings carefully. See [Wi-Fi hotspot](#wi-fi-hotspot) to create the AP connection.

[Firewall](firewall.md) describes the nftables firewall.

When a setting goes away, Forma returns it to its state before Forma. The system receipt `/var/lib/nix-config/arch/receipts/system.json` records each change:

- The locale, console and hostname get their values before Forma back. A file that Forma created goes away.
- The `locale.gen` block goes away, and `locale-gen` runs.
- The hotspot connection gets its properties back. An AP that Forma brought up goes down. The connection and its credentials stay.

A value that changed since Forma set it stops the deployment. Restore it, or run `forma forget <kind>:<name>` to leave it unmanaged. The kinds are `locale`, `console`, `hostname` and `hotspot`.

The time zone, timesyncd, journald, logind and fstrim are [files under /etc](native-files.md#files-under-etc) and [system units](native-files.md#system-units). These rules apply when one goes away:

- The time zone link returns to the link or the file before Forma. Without one, it goes away.
- The drop-in goes away. journald restarts and logind reloads.
- `systemd-timesyncd.service` and `fstrim.timer` return to their state before Forma. A timer that ran before Forma gets its catch-up back, and this can start an overdue TRIM.

To leave one unmanaged, name its file. Examples are `forma forget file:systemd/journald.conf.d/60-nix-config.conf` and `forma forget file:localtime`.

## Locales

`i18n.generated` and `i18n.lang` accept a supported UTF-8 locale. This is a name that glibc's `SUPPORTED` list gives with the charset `UTF-8`. Examples are `en_US.UTF-8`, `ur_PK`, `sr_RS@latin` and `C.UTF-8`. The option type checks the syntax of the name: a language, an optional territory, an optional `.UTF-8` and an optional modifier. A name of another charset, such as `en_US.ISO-8859-1`, stops the evaluation.

Each platform checks the name against glibc's list. On NixOS, the `glibcLocales` build refuses a name outside the list. On Arch, preflight compares each name in `i18n.generated` with `/usr/share/i18n/SUPPORTED`. A name without a `<name> UTF-8` line stops the deployment before `/etc/locale.gen` changes. A host without `SUPPORTED` gets no check.

## Kernel modules and sysctl

Features declare the kernel settings that they need. Forma loads the declared modules before it starts system units. Bluetooth enables the `bluetooth` module. Virtualization loads `bridge`, `br_netfilter` and `veth` and enables IPv4 and IPv6 forwarding and bridge filtering. The hotspot and Tailscale enable IPv4 forwarding. A service outside Forma that needs forwarding, such as Docker, needs its own `boot.kernel.sysctl` keys. Change the kernel settings with these options:

- Override a sysctl key.
- Set a key to `null` to withdraw management.
- Replace the module list with `lib.mkForce`.

## GRUB kernel arguments

Declare arguments for normal Linux entries with `boot.grub.kernelParams`:

```nix
boot.grub.kernelParams = [ "fbcon=nodefer" ];
```

This option requires an installed Arch GRUB menu at `/boot/grub/grub.cfg`.
Declare each argument once as a name or a `name=value` pair without spaces.
Forma keeps matching arguments from GRUB defaults and adds missing arguments through a drop-in.
Fix conflicting values or dynamic kernel assignments in the native GRUB defaults before deployment.
Forma checks the generated menu before replacing it. Reboot to apply the new arguments.
Removal or uninstall removes the drop-in and regenerates the menu from the native defaults.

If regeneration fails, fix the reported cause and repeat the command. The last valid menu stays in place.

## GRUB password

Without a GRUB password, a person at the keyboard can edit a boot entry and get a root shell.
`boot.grub.password` closes that path. It is off by default.
GRUB then asks for a user name and a password before these actions:

- Edit an entry or open the GRUB command line.
- Start a recovery entry of this system or the firmware setup.
- Start an entry that Forma does not generate.

The entries that `os-prober` adds for other systems start without a password. This includes the recovery entries of another Linux system.
Normal entries, their submenu and the fallback entries start without a password. The machine still boots without a person.

1. Create the directory:

   ```bash
   sudo install -d -m 700 /etc/nix-config-secrets
   ```

2. Create the hash file. This command shows no prompt. Type the new password, press Enter, then repeat both.

   ```bash
   sudo sh -c 'umask 077; grub-mkpasswd-pbkdf2 | awk "/grub.pbkdf2/ { print \$NF }" > /etc/nix-config-secrets/grub-password'
   ```

3. Declare the file:

   ```nix
   boot.grub.password.hashFile = "/etc/nix-config-secrets/grub-password";
   ```

4. Deploy, then reboot one time at the machine.
5. Verify that the machine starts without a key and that `e` in the menu asks for the user name.

The user name is `root`, unless you set `boot.grub.password.user`. It is no system account.
GRUB reads the keyboard with the US layout.

- Keep the hash file as a regular file of root with mode `0600` or `0400`. Do not declare it in `environment.etc`: the Nix store is readable by all users.
- To change the password, write a new hash file and deploy.
- Forma makes the menu readable by root only. A FAT boot partition needs the mount options `fmask=0077` and `dmask=0077`.
- Removal or uninstall removes the password from the menu. The hash file stays.

### Entries of your own

Entries in `/etc/grub.d/40_custom`, `/etc/grub.d/41_custom` and `/boot/grub/custom.cfg` ask for the password. The EFI BootNext entries also ask.
To start your own entry without a password, add `--unrestricted`:

```bash
menuentry 'Other system' --unrestricted {
  chainloader /EFI/other/loader.efi
}
```

A default entry that asks for the password stops an unattended boot. So Forma refuses these settings:

- `GRUB_DEFAULT=saved`, or a default that is not the index, title or ID of a normal entry. Set `GRUB_DEFAULT=0`.
- An entry before the first Linux entry that has no `--unrestricted`.
- GRUB users of your own, such as `GRUB_USERS` in the native defaults.
- A line outside a menu entry, in the menu or in `custom.cfg`, that changes `default` or `superusers`, or reads another file.

Do not select a protected entry with `grub-reboot`. The next boot then waits for the password.

### Limits

- The password does not protect the secrets of the keyring. The login password protects them.
- The password does not protect the disk. A person can start another medium or remove the disk.
- Set a firmware password and a fixed boot order to block other media. Forma cannot set them.
- Only disk encryption protects the data on a removed disk.

## SSH remote login

`services.ssh.remote` runs an OpenSSH server for remote login. Arch and NixOS get the same settings:

```nix
services.ssh.remote = {
  enable = true;
  port = 2222;
  authorizedKeys.alice = [ "ssh-ed25519 AAAA... alice@laptop" ];
};
```

- sshd accepts keys only. Set `passwordAuthentication = true` to accept passwords too.
- Root cannot log in. Keyboard-interactive login stays off.
- Forma writes the keys of each account to `/etc/ssh/authorized_keys.d/<account>`. Keys in `~/.ssh/authorized_keys` work too.
- Each account in `authorizedKeys` must be a login account in `users.users`.
- The [firewall](firewall.md#feature-rules) accepts the port.
- sshd makes its host keys at its first start. Forma does not manage them.

Before you change the port or the keys over SSH, keep the current session open. Then test a new login.

On Arch, Forma writes `/etc/ssh/sshd_config.d/00-nix-config.conf`. sshd keeps the first value that it reads, so this drop-in wins over the other drop-ins. `Port` lines add up: a `Port` line in another file keeps that port open too. Remove such lines. A change reloads `sshd.service`, and open sessions stay. Forma saves a key file that already exists, and withdrawal restores it.

Withdrawal removes the drop-in and the key files. On Arch, an sshd that ran before Forma keeps running and reloads its own configuration. Otherwise, sshd stops.

## PowerPanel (CyberPower UPS)

`services.powerpanel` manages `/etc/pwrstatd.conf`, the `powerpanel` AUR package and `pwrstatd.service`. A power failure starts a shutdown at once only with `powerfailShutdown`. Otherwise, a Battery Low event starts it, as `lowbattThreshold` and `runtimeThreshold` define. Before you change the policy, inspect `powerfailShutdown`, `lowbattThreshold`, `runtimeThreshold` and `lowbattShutdown`.

The deployment user joins `power`. So it can run `pwrstat -status` and `pwrstat -config` without root. A changed daemon configuration restarts a running service once, through `restartTriggers`.

## Wi-Fi hotspot

Forma adopts a NetworkManager AP connection by unique name and manages its public properties. `forma hotspot prepare` creates that connection. NetworkManager retains the UUID, WPA credentials and other fields. The adapter does not read or print the password.

### Preparing the connection

Before you deploy with `networking.hotspot`, do these steps:

1. Start NetworkManager. On a new host, deploy once without `networking.hotspot`.
2. Declare `networking.hotspot`.
3. Run `forma hotspot prepare`. Type the password twice.
4. Make sure that the declared wireless and uplink interfaces exist.
5. Make sure that no other connection holds the wireless interface.

```bash
forma hotspot prepare
forma switch
```

Prepare creates a WPA2 (RSN, CCMP) AP with the declared properties and `autoconnect` off. It writes the password only into a root-only keyfile under `/etc/NetworkManager/system-connections/`. A password has 8 to 63 printable ASCII characters, or 64 hex digits. Prepare stops and writes nothing when the connection or its keyfile exists. When NetworkManager does not load the keyfile, prepare removes it again. You can also create the connection by hand.

The deployment applies the declared `autoconnect`. With `autoconnect = true`, it starts the AP. With `autoconnect = false`, run `nmcli connection up <connection>`.

Set `networking.hotspot.interface` and `.uplink` for the hardware. Otherwise, disable the feature. Missing interfaces, duplicate or non-AP connections, unsafe ownership and failed queries stop the system preflight.

### Deploying and verifying

```bash
forma switch
nmcli -f DEVICE,TYPE,STATE device status
sudo nft list table inet nix-config
```

Changed AP properties can activate the connection again and briefly disconnect clients. An unchanged healthy AP keeps running. With the firewall, Forma accepts IPv4 DHCP, gateway DNS and forwarding for the chosen subnet and uplink. NetworkManager supplies NAT. Other traffic stays default-deny.

Check address assignment, DNS and internet access from a client. `iw dev <interface> info` shows radio state.

## Changes and recovery

Adapters compare content, owner and mode before atomic replacement. A logind change applies at once through a reload, and open sessions stay. fstrim keeps the native schedule with catch-up disabled. Preflight refuses these conflicts:

- A drop-in from another source that overrides a declared value.
- Another TRIM schedule or time provider.
- A hardware clock in local time.

To recover from a failure, follow [Recovery](operation.md#recovery).
