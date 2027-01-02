# Development

This guide gives contributor procedures. [AGENTS.md](../AGENTS.md) holds the rules for changes.

## Generated references

`docs/reference/` holds the [option](reference/options.md), [CLI](reference/cli.md) and [package](reference/packages.md) references. Do not edit them by hand.

Run `just docs` after a change to an option declaration, `forma --help`, the package catalog or a package inventory. It copies the references from the `docs` flake package. `just check-fast` runs the `docs-reference` check, which fails while a reference is stale.

## Checks

`just check` builds every flake check. It runs one Nix build for the other checks, one for the package checks and one for each VM check. One build of all checks needs too much memory. A failed build does not stop the next one.

`just check` does not evaluate the other flake outputs. The `Evaluate Flake Outputs` job of Validate evaluates them on each change. To evaluate them locally, run `nix flake check --no-build` after `just check`. It evaluates with a read-only store, so it fails while a generated file of a check is missing from the store. A whole-flake evaluation needs about 16 GB of memory.

Validate skips a check that passed before with the same derivation. `scripts/build_checks.py` keeps a record of the derivations that passed, and Actions caches it. These rules apply:

- The path of a derivation changes with each file, dependency and lock that the check reads. Then the check builds again.
- A failed check is not in the record, so the next run builds it again.
- A change to the Nix installation, the workflow, the action or the script starts an empty record. That run takes about 35 minutes.
- A branch reads the records of `main` and writes only its own.
- Publish Release uses no record. To build each check on request, run `gh workflow run validate.yml -f fresh=true`.

`just check-fast` builds the format, lint, type, interface and reference checks.

Both recipes and Validate build through `scripts/build_checks.py`. After a failure, the last lines are `failed NAME` for each failed check.

`just fmt` formats the files of each language in place. Paths limit the run, as in `just fmt docs lib`. `source-format` and `source-lint` run the same formatters and the linters. `powershell-source` does both for PowerShell, and runs again only after a change to a PowerShell file. `source-gate` gives the formatters and the linters eight violations, and fails when one passes. `just check-hyprland` runs the tests of the Hyprland configuration.

## Python tests

A Nix check starts each Python test in the same way, with its inputs by name. Follow these rules for a new test:

- Write a unittest file in the `tests` directory of its feature, and end it with `unittest.main()`.
- Declare its check with `pythonTest` of [`checks/lib.nix`](../checks/lib.nix), and give it `file` and `inputs`.
- Read the inputs from the JSON in `TEST_INPUTS`, as in `json.loads(os.environ["TEST_INPUTS"])["script"]`. Never read `sys.argv`: a moved argument reaches the wrong name in silence.
- Take shared helpers from [`checks/testing.py`](../checks/testing.py), as in `from testing import load_module`.
- Write a fake program with `write_executable` of host-engine when the test runs on `adapterPython`.

A test that `just` or a VM starts as a command-line program takes arguments instead.

## Container test

`just container-test` runs the checked-in install script and [container configuration](../checks/container/configuration.nix) in a temporary systemd Arch container. It verifies these behaviors:

- Missing-package rejection and update.
- A patched package build from a fixture PKGBUILD, and no rebuild on a second update.
- An AUR build of a fixture split base at its locked commit, and the removal of its package after withdrawal.
- A manual `makepkg` download that restarts on a slow local host, and the makepkg agents before deployment, after it and after uninstall.
- A run of the installed Codex under `--strict-config` against the deployed llama.cpp profile and a fake endpoint.
- The command completions of `forma` in the zsh of Arch, which is the login shell.
- A second deployment that changes nothing, and an unchanged plan.
- A withdrawal generation that removes declared files, a unit, a drop-in and a sysctl value.
- Uninstall, and a second uninstall that changes nothing.
- Installation of a new minimal machine.
- Nix store integrity.

The test disables hardware and kernel features that the container cannot use. The script seeds the AUR clone of the fixture base in `~/.cache/forma/aur/clones`, because no AUR server has that base.
The container uses the pasta network on every host. It gets the flake inputs from the host store, so `forma install` fetches no flake input. Each deployment stops after 10 minutes and fails with its log. Each download gets a second try.

Each step prints its duration. The installation of a new machine prints three durations: the source copy and prerequisites, `forma install`, and `forma status` with `forma changes`. The pacman cache persists in the `forma-container-pacman` volume, pruned to one version of each package. The AUR sources persist in the `forma-container-aur-sources` volume, with the sources of the last built commit of each AUR base. The new machine gets a copy of `checks/fixtures/aur.lock`, so the AUR builds use fixed commits. `--keep` keeps the test container and the logs. A failed test keeps its logs and prints their directory. In Actions, Test Deployment Lifecycle uploads them as the `container-test-logs` artifact, also after a cancellation.

`just aur-lock` moves `checks/fixtures/aur.lock` to the AUR head with `--yes`, without a review. It sets `FORMA_AUR_LOCK`, which replaces the lock path of `forma upgrade aur`. Run it when the fixture declares a new AUR package.

`just check-patched PACKAGE` builds, tests and installs a patched package, `noctalia` or `gnome-keyring`, with makepkg in an Arch container. It keeps a ccache in `~/.cache/forma/ccache` unless you give another directory.

`just arch-lock` types passwords into the lock screen of the fixture machine, in a VM with the packages of Arch. The VM checks of NixOS run other versions of hyprlock, Hyprland and PAM. It needs podman and `/dev/kvm`, and no root. Podman builds the images `localhost/forma-arch-lock`, and the NixOS test driver starts a disk from each one. It does this two times, with gnome-keyring and with Cifra. The second VM reads the Nix store of the host. The disks are in `~/.cache/forma` during the test. The images stay, so a later run downloads no package until the lock file below moves. An image of an earlier run stays without a name, and `podman image prune` removes it.

[`checks/arch.json`](../checks/arch.json) locks the Arch base of the Arch containers: an Arch Linux Archive date and an `archlinux` image from the day before. The container test, `just arch-lock`, `just check-patched` and the Hyprland job of Validate install the packages of that date. A test result then changes only with the code or with this lock. The ISO test installs the packages of that date too: it sets `FORMA_TEST_SNAPSHOT`, which only the ISO installer reads. An ordinary installation takes the newest day before today that the archive holds. Update Flake Lock moves the lock to that day each week. To move it by hand, run `python3 scripts/arch_pin.py update`.

## Workflows

| Workflow | Runs on | Covers |
| --- | --- | --- |
| Validate | pushes to `main`, pull requests, request | flake checks, NixOS VM checks, the evaluation of every flake output, installer policy, Hyprland, `just arch-lock`, the WinBoat guest scripts and server on Windows |
| Test Deployment Lifecycle | deployment changes in pushes to `main` and pull requests, weekly, request | `just container-test` |
| Test ISO Installation | installer changes in pushes to `main` and pull requests, request | fresh and restore ISO installations; with the `patched_noctalia` input, as in Publish Release, the fresh one builds the patched Noctalia |
| Build Patched Packages | changes of the patched packages and the lock in pushes to `main` and pull requests, weekly, request | `just check-patched` for each package |
| Publish Release | request; on a branch it runs the four workflows only, and a pushed tag starts nothing for now | all four workflows above, then the release |
| Update Flake Lock | daily for the patched packages and WinBoat, weekly for the rest, request | the Arch releases of Noctalia and gnome-keyring, the flake inputs and `checks/arch.json`; it lands each update that passes the first four workflows. It prepares a new WinBoat on a branch and never lands it |

## Automatic updates

Update Flake Lock pushes to `main` without a review. It does steps 1 and 3 daily and all steps weekly:

1. It moves the pins of Noctalia and gnome-keyring to their releases in Arch `extra`, one after the other. It drops each patch that the release contains. The other patches must apply without fuzz. A new release waits until the Arch Linux Archive holds it for the date of the next test base.
2. It updates the flake inputs. A failed update of a patched package does not stop this step.
3. It opens an issue when nixpkgs has a new WinBoat, and [prepares the release](#a-new-winboat) on a branch. It never lands this branch.

Each update is one commit on a branch `automation/*`. After an update of step 1 or 2 lands, Validate runs on `main` to record the passed checks. When a workflow fails two times, `main` stays as it is. An issue then names the failed run, and the next update that lands closes it.

When the tests reject the update of a patched package, or its patches do not fit, the schedule gives one notice. It tries again after one of these events:

- Arch has a new release.
- The module of the package, `modules/noctalia/` or `modules/keyring/`, changed.
- You closed the issue.

To repeat an update at once, run `gh workflow run update-flake-lock.yml`.

The workflow lists the inputs that it moves. A new input stays until you add it there.
The inputs `matt-pocock-skills`, `obsidian-skills` and `vercel-skills` hold instructions of other authors for agents, so they stay. To move them:

1. Run `nix flake update matt-pocock-skills obsidian-skills vercel-skills`.
2. Read the changes of the skills.
3. Run `just check`, then commit the lock.

The inputs `host-engine` and `gitlab-runner` stay too, because their code runs as root on a host. To move them:

1. Run `nix flake update host-engine gitlab-runner`.
2. Read the changes of both repositories between the old and the new commit.
3. Run `just check` and `just container-test`.
4. Commit the lock with `fix` or `feat`, so that the changelog names the change.

The input `cifra` stays as well, because its programs hold the secrets of the user. To move it:

1. Run `nix flake update cifra`.
2. Read the changes of the repository between the old and the new commit.
3. Run `just check`. It starts the VM tests of the keyring.
4. Commit the lock with `fix` or `feat`.

When a release contains every patch of a package, an issue asks you to remove the patched build. Until then, the build follows Arch without a patch.

When the update of a patched package stops, do the step that the issue names:

- A patch does not apply: rebase it onto the new tag and write it to the module. If upstream fixed the fault in another way, delete the patch and its name in `source.json`.
- Arch changed the PKGBUILD: apply the change to `module.nix`. Then set `archPackaging` in `source.json` to the digest in the issue.
- Arch changed an install script: copy it to the module.
- Arch changed the epoch: set `archEpoch` in `source.json`.

Push the correction, then start the workflow again.

### A new WinBoat

`modules/winboat/recipe/` is an unchanged copy of the recipe of nixpkgs. `modules/winboat/overlay.nix` holds every change of Forma.

For a new release, the workflow copies the recipe to the branch `automation/update-winboat`. Then it applies the patches and edits of Forma to the new source. When they fit, it runs the first four workflows on the branch. A comment in the issue gives the result:

- The branch is ready.
- A workflow failed two times. The comment names the run.
- The release does not fit the overlay or the patches. The comment shows the errors, and the workflow fails.

A test without a result, such as a missed deadline, runs again each day. The last line of the issue text records a result, and then the schedule stops. A closed issue also stops the preparation. To test an open issue again, run `gh workflow run update-flake-lock.yml`. This replaces the branch, so keep your own commits on another branch.

Only a new version starts a copy. A change of the recipe in nixpkgs without a new version arrives with the next release.

No check installs a Windows guest. To land the release:

1. Fetch the branch. Compare its version with the title of the issue, because a newer release replaces the branch.
2. Make a branch of your own from it.
3. Rebase your branch onto `main`. The result in the issue is for an older `main`.
4. Rebase each patch that does not apply.
5. When the log names another Windows image, set `dockurVersion` and its hash in `overlay.nix`. Then rebase the `dockur-*.patch` files.
6. Run `just check`.
7. Try a new guest installation with the package.
8. Squash the changes to one commit of your own, `feat(winboat): adopt WinBoat X.Y.Z`.
9. Push it to `main`.
10. Close the issue.
11. Delete the branch `automation/update-winboat`.

## Native Runner test

The [Runner VM fixture](../modules/gitlab-runner/tests/native-vm.nix) exercises real accounts, subordinate allocations, user services, sockets and rootless containers.
It uses local HTTPS health and a deterministic image containing the locked Nixpkgs Runner binary.
Its TLS private key exists only inside the temporary guest.

The fixture simulates Arch package inventories, unrelated adapters and home activation inside a NixOS VM.
It does not verify Arch package installation, official image contents, registration or GitLab jobs.
`just check` builds this native lifecycle test with the published controller from the lock file.
The VM checks need KVM access. Missing KVM access fails `just check` and Validate.

## System settings checks

Run the system settings checks in isolation:

```bash
nix build --no-link --show-trace --print-build-logs \
  .#checks.x86_64-linux.system-settings-interface \
  .#checks.x86_64-linux.system-settings-tests \
  .#checks.x86_64-linux.core-tests \
  .#checks.x86_64-linux.arch-switch-tests \
  .#checks.x86_64-linux.firewall-ruleset
```
