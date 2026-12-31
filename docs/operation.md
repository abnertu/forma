# Operation

Run `forma` as the deployment user on Arch Linux `x86_64`. The login account must exist and belong to `wheel`. Nix and the required native commands must be available. A machine with AUR packages needs `git` and `makepkg`. Declared `lib32-*` packages need `[multilib]`. The running kernel needs its matching module directory.

The [CLI reference](reference/cli.md) lists the commands and their arguments. This guide gives their behavior beyond `--help`.

On a host without Nix, follow [Install](install.md). Before the first deployment, read [configuration](configuration.md) and the preparation guide of each enabled feature.

The home generation supplies `forma` and bash and zsh completions. Before the first home activation, run `nix run .#forma -- <command>` from the machine checkout.

## Deploy a change

1. Edit the machine configuration.
2. Run `forma plan`. Review the changes.
3. Run `forma switch`.
4. Commit the change.

`plan` compares packages, native state, module readiness and the home generation. It lists each change. The last line of each group gives the number of changes and of unchanged resources. The prefixes are `~` changed, `+` added, `-` skipped or a note, and `!` conflict. A conflict fails the plan. `--verbose` also lists each unchanged resource, with the prefix `=`. System settings show preflight results, not individual changes.

A routine `switch` installs nothing. It exits 3 when packages are missing. Then run `forma upgrade system`. On a terminal, it asks you to review each AUR change before `aur.lock` moves. Then it moves `arch.snapshot` to the newest archived day, fully upgrades pacman and builds the AUR packages whose lock moved. When a new AUR commit waits for a review, a warning names the package. That package keeps its locked commit while the repository packages upgrade. A new maintainer at the same commit gives no warning. [Locked package versions](packages.md#locked-package-versions) and [AUR packages](packages.md#aur-packages) describe the locks. On Arch, an upgrade restarts a running unit when its declared `package` changes and `restartIfChanged` is `true`. Over SSH, such as through Tailscale, the session can drop. Then rerun `forma switch` to finish. A kernel upgrade can need a reboot. The final `checkhealth` report does not change the exit status of the upgrade.

sudo asks for the password once in a deployment. While `arch-switch` runs, Forma renews the sudo timestamp with `sudo -n -v` each minute. So a long build asks no second time. Forma never reads or stores the password. The renewal keeps the timestamp valid for the whole deployment. sudo asks again at a later stage when its policy refuses a renewal:

- `timestamp_timeout=0`.
- A `timestamp_timeout` below one minute.
- A timestamp that expired before the renewal began.

After a refusal, the renewal stops until the next successful `sudo -v` of the deployment. A machine with `NOPASSWD` for some commands only still has a timestamp, and the same rules apply. The renewal serves each `timestamp_type`. The renewed timestamp serves these commands:

- With the default `tty`, each sudo command in the terminal that runs `forma`.
- With `global`, each sudo command of the user, in every terminal.
- With `ppid`, the sudo commands of `arch-switch` alone. A sudo command that `makepkg` runs itself in an AUR build has its own record and still asks.

The renewal ends with `arch-switch`, before the home stage. After the home stage, `sudo nix-env --set` registers the system generation. When the home stage outlasts `timestamp_timeout`, that command asks again.

`build` prints the deployment artifact path, also after a cached build.

## Withdraw a resource

1. Remove the declaration, or set its option to `false`.
2. Run `forma plan`. Each withdrawal line has the form `~ <resource> (withdrawn, <action>)`.
3. Run `forma switch`.

![Declare a file and a service, deploy them, revert the commit and deploy again: both are gone](assets/demo.gif)

The recording deploys one file and one service, and then reverts the commit that declared them. The second switch removes both.
The recording runs in a temporary Arch container, which has no kernel of its own.

A withdrawn resource returns to its state before Forma. A service account is disabled and stays, and `wheel` stays. [Native files](native-files.md) and [Packages](packages.md) give the rules for each kind.

## Upgrade Forma

`forma upgrade self` refreshes only the lock entry of the `forma` input. It keeps the URL of that input in `flake.nix`:

- `github:abnertu/forma` follows `main`.
- `github:abnertu/forma/<branch>` follows that branch.
- `github:abnertu/forma/vX.Y.Z` stays at that tag. To move to another tag or to `main`, edit the URL first.

A failed update restores `flake.lock`. The command prints the old and the new revision, shows the plan and asks before `switch`. Without `--yes` and without a terminal, it stops after the plan. A switch that stops at missing packages exits 3. On a terminal without `--yes`, the command then asks to run `forma upgrade system`. After the switch, review and commit `flake.lock`.

To try local Forma changes, pass `--override-input forma path:<checkout>` to `plan` or `switch`. It applies to each Nix evaluation. Before routine use, publish the change and adopt it with `forma upgrade self`.

## Inspect the machine

`checkhealth` reports these findings, and exits 1 when it finds one:

- Revision drift and pending work.
- Missing kernel modules.
- Failed or unstarted units.
- A session that started without its [lock](desktop.md#session-lock), or whose next start is unlocked.
- A locked [keyring](desktop.md#keyring), or another program that serves the secrets.
- Uncaptured Noctalia preferences.
- Backup files beside managed home files.
- A development link whose local source is missing.
- Packages that two managers install.
- A patched package that differs from its declared build, or whose repository release is newer or older than the release that the build follows.
- A [WinBoat guest](desktop.md#winboat-guest-apps) report that names a problem or that Forma refused.
- A declared mirror that does not answer with its sync time, or that last synced more than one day ago.

`changes` reads package changes from the pacman log since the start of the last update. `--since` takes an ISO date or time.
`packages` is described in [Inspect packages](packages.md#inspect-packages).
`generations` lists the system generations. Each switch registers one: the NixOS system profile, or `/nix/var/nix/profiles/nix-config-system` on Arch. A system generation embeds its home generation.
`rollback [GENERATION]` switches to an earlier system generation with its home, by default the one before the current one. The switch registers it as the newest generation. An Arch rollback runs its deployment with `--update`, so packages follow its locked archive date and AUR commits.
The next `switch` after a `rollback` activates the current declaration again.
With `nix.gc`, a generation older than `keepDays` can go away. [Disk space](#disk-space) describes which generations stay.

## Disk space

These items grow without a limit unless you remove them. Forma removes the first two on a timer.

- `nix.gc.enable = true` removes unused store paths and the system and home generations that are older than `keepDays`.
  - The current generation stays.
  - Of the older generations, the newest stays too, because it was active at that age. It is the rollback target.
  - After `keepDays` days without a switch, only the current generation stays.
  - To collect once, run `sudo nix-collect-garbage --delete-older-than 30d`.
  - To collect the home profiles once, run `nix-collect-garbage --delete-older-than 30d`.
- `arch.paccache.enable` runs `paccache.timer`, which keeps three versions of each package in `/var/cache/pacman/pkg`. `arch.paccache.keep` sets another count, through `/etc/conf.d/pacman-contrib`. An upgrade of `pacman-contrib` replaces that file, and the next deployment writes it again. `sudo paccache -rk1` and `sudo paccache -ruk0` remove more. A rollback downloads its packages from the archive of its `arch.snapshot` date, so it does not need the cache.

Collection keeps each store path that a GC root names. `nix-store --gc --print-roots` lists the roots:

- A `result` link in a checkout is a root. Remove it to free its closure.
- A Forma command that builds the deployment roots it through a link in `$XDG_RUNTIME_DIR/forma/` while it runs. Without a usable runtime directory there is no root.
- The runtime directory goes away when the last session of the account ends, unless lingering is on. A deployment that still runs in tmux then loses its root.
- An Arch `rollback` has no such root. A collection that starts during a rollback to a generation older than `keepDays` can remove that generation. Before such a rollback, run `sudo systemctl stop nix-gc.timer nix-gc.service`.

`nix.settings.auto-optimise-store = true` replaces identical store files with hard links. `nix-store --optimise` does it once.

Forma does not own these items. Check each one before you remove it:

- The yay cache: `yay -Sc`. Forma's AUR sources in `~/.cache/forma/aur/sources` can go at any time, as [AUR packages](packages.md#aur-packages) describes.
- Orphan packages: review `pacman -Qdtq` before `sudo pacman -Rns`. A package that Forma declares is explicit and never an orphan.
- The journal: set `services.journald.systemMaxUseMiB` or `maxRetentionDays`. `sudo journalctl --vacuum-size=500M` removes old entries once.
- Core dumps: `coredumpctl list` lists them. They stay in `/var/lib/systemd/coredump`.
- Containers: `podman system df` shows the space. `podman image prune` removes unused images. A volume holds data, so check each one in `podman volume ls` before you remove it.
- Other caches: `du -xh --max-depth=1 ~/.cache | sort -h` and `sudo du -xh --max-depth=2 / | sort -h | tail` find the large directories.

## Failure boundaries

Deployment does these steps:

1. Preflights core state and optional modules.
2. Converges packages, only during an update.
3. Converges native state.
4. Activates the embedded home.

If home activation fails, the Arch changes stay.

A module can skip as `not ready` only before its preparation has ever completed. Forma does not touch the files and services of a skipped module. Each of these conditions stops the run:

- Invalid receipts.
- Checksum drift.
- A file conflict that [Files under /etc](native-files.md#files-under-etc) describes.
- A host deployed by an older Forma without receipts.
- Ownership conflicts.
- Missing core hardware.
- Failed native commands.
- A readiness change after preflight.

## Uninstall

`forma uninstall` stops Forma from managing this Arch machine. Use it to leave Forma, or before you adopt a breaking release. For day-to-day changes, set an option to `false` or remove its declaration instead.

Uninstall leaves no system generation to roll back to. The core, system and AI records are all checked for drift before any extension hook or withdrawal runs. Then uninstall withdraws everything that a deployment would withdraw when all declarations go away:

- Policy that opted-in extension adapters withdraw in their purge phase.
- The AI Tailscale route, Caddy site and llama-swap configuration.
- Units, including the firewall unit, which removes the firewall table. A packaged unit returns to its state before Forma. A packaged unit that keeps running drops the withdrawn configuration, as [System units](native-files.md#system-units) describes. Network units such as NetworkManager and tailscaled stop last.
- Recorded `/etc` files. Adopted files get their originals back.
- System settings, as [System settings](system-settings.md) describes for a withdrawn setting.
- Group memberships, file capabilities, sysctl values and kernel modules that Forma set. `wheel` stays.
- The sysusers file of the system accounts. The accounts are disabled. The accounts and groups stay.
- The repository, the `nix.conf` block and the initramfs block. The boot images are rebuilt.
- The GRUB drop-ins. The menu is regenerated from the native defaults. The GRUB password file stays.
- The deployment state under `/var/lib/nix-config/arch`.
- The system generations under `/nix/var/nix/profiles/nix-config-system`.
- The packages that Forma installed, last, in one transaction. A package that another package needs stays as a dependency. The owner of an account's login shell stays.

Uninstall keeps these items:

- Packages that existed before Forma, login and system accounts, system groups, registrations, mutable data and prepared AI artifacts.
- The home, as NixOS keeps it when a Home Manager declaration goes away. Home Manager does not activate. The home files and `forma` stay usable, so `forma switch` can deploy again.
- With `nix.gc`, the user `nix-gc.timer` of the home. It keeps removing old home generations and unused store paths.

A second uninstall changes nothing.

[Machine extensions](native-files.md#machine-extensions) gives the order and failures of extension purge phases.

### Leave Nix completely

Uninstall keeps Nix and the home generation. To remove them too, do these steps after uninstall:

1. Stop the home collection timer: `systemctl --user disable --now nix-gc.timer`.
2. Replace each Home Manager link in the home with a copy of its file: `cp --remove-destination "$(readlink -f FILE)" FILE`. A copied file that names a store path stops working after the next step.
3. Remove the Home Manager profile: `rm ~/.local/state/nix/profiles/home-manager*`.
4. Delete the unused store paths: `nix-collect-garbage -d`.
5. Remove Nix with pacman, if Forma did not install it: `sudo pacman -Rns nix`.

## Progress and diagnostics

On a terminal, the style of a word or a line shows what needs attention:

| Style | Meaning | Examples |
| --- | --- | --- |
| Green | A good state, an addition or an applied change | `ok`, `+` in a plan, `updated`, `removed` |
| Yellow | A change that waits for the next run | `~` in a plan, `pending` in `packages` |
| Bold yellow | Something to read or do | `warn`, `warning:`, `SKIP`, `kept`, a reboot |
| Bold red | An error | `forma:`, `!` in a plan |
| Bold cyan | A heading or a label | `[1/2] Arch system` |
| Cyan | A command to run | `forma upgrade aur` |
| Dim | Nothing to do, or an old version | `=` in a plan, a result line that counts no change |
| Bold | A count above 0, or the active generation | `2 files updated` |
| Amber | Forma works. On a terminal with 16 colors, it is cyan | The turning block beside a running task |

A diff in the AUR review shows added lines in green and removed lines in red.
The turning block and the mascot below `checkhealth` are signs without a word. The block stands beside the name of the task, and the mascot repeats the state of the lines above it. No other style replaces a word, so plain output holds the same text.
The font of the Linux console has no such block, so that console shows ASCII signs.
The mascot has its colors when each line above it is `ok`. It is gray and its loose block lies on the ground when a line says `warn`.
The mascot shows only on a terminal with 256 colors or more, and only when the window has room for it below the lines.
`NO_COLOR`, `TERM=dumb` and a non-empty `CI` disable the styles.
Redirected output is plain. The `forma` command decides for stdout and stderr separately.
A deployment prints its result lines plain if stdout or stderr is redirected, or in verbose mode.
Nix, pacman and extensions choose their own colors. Home Manager does so with `--verbose`.

Nix reports build progress. Deployment tracks running, finished, skipped and failed tasks. Deployment displays native tool output when necessary. Each of these selects plain logs: verbose mode, redirected stderr, `TERM=dumb`, a `NO_COLOR` value or a non-empty `CI`. Verbose mode reaches Nix, Home Manager and privileged adapters.

The home stage hides the progress lines of a successful Home Manager activation. Each other line stays visible, so that you see a warning. A failure shows the complete log, and so does `--verbose`. The last line tells whether the home generation is new.

Adapter failures report the command, exit code, stdout, stderr and partial timeout output. Secrets are redacted.

## Recovery

| Result | Next step |
| --- | --- |
| Exit 2 | Correct the arguments |
| Exit 3 | Review missing packages and run `upgrade system` |
| Exit 130 | The review stopped. Run the command again |
| AUR changes wait for a review, exit 0 | Run `forma upgrade aur` on a terminal, and accept, skip or reject each change. Or run `forma upgrade aur --yes`. Then run `forma upgrade system` |
| A PKGBUILD does not generate its `.SRCINFO` | Restore the `aur.lock` entry of the package from Git. Then run `forma upgrade aur` and reject the commit. For a first entry, withdraw the package |
| Exit 75 | Wait for the lock or boot a kernel matching installed modules |
| Module skipped | Complete its preparation |
| Native or home failure | Fix the reported cause, then run again |

Managed mutations first write a pending marker under `/var/lib/nix-config/arch/`. They clear it after success. Keep markers during recovery. Healthy reruns keep identical files and healthy services. Uninstall is not a recovery shortcut. Run `forma --verbose switch` for native diagnostics.

The receipt at `/var/lib/nix-config/arch/receipts/core.json` records each file that Forma writes. The [AI resources](ai.md#withdrawal) have a receipt of their own. Saved originals stay under `/var/lib/nix-config/arch/adopted/`, readable only by root. Never edit or copy them by hand. An interrupted run completes its record on the next run. A corrupt receipt stops the deployment. Without a receipt, an existing file identical to its declaration counts as Forma's own, and withdrawal removes it.

When a run stops with `deployed by an older Forma`, run `forma uninstall` with the installed older Forma. Then switch again.

`forma forget` drops one record and its saved original. The file stays as it is.
