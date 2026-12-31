# Record the demo

[record.py](record.py) records the README GIF in a temporary rootless Podman container.
It never deploys to the host, and it needs no sudo.

| GIF | Tape | Story |
| --- | --- | --- |
| `docs/assets/demo.gif` | [demo.tape](demo.tape) | Show a declared file and service. Plan, switch and check both. Revert the commit, plan, switch and check that both are gone. |

## Record

The host needs rootless Podman, Git, `script` from util-linux and Nix.
[VHS](https://github.com/charmbracelet/vhs) and ffmpeg come from the nixpkgs revision that `flake.lock` pins.

1. Commit the recorder, the tape and `machine/`. Push the commit to `main`.
2. Run the recorder from the repository root:

   ```bash
   nix shell --inputs-from . nixpkgs#vhs nixpkgs#ffmpeg -c python3 docs/assets/demo/record.py
   ```

3. Inspect the first, the middle and the last frame of the GIF.
4. Commit the GIF. Write `Recorded from commit <sha>.` in the commit body, with the commit that the recorder printed.

Never run the recorder automatically.

| Option | Effect |
| --- | --- |
| `--out DIR` | Also copy the GIF, the transcript and the status file to `DIR`. |
| `--rehearse` | Record a commit that is not on `origin/main` into `--out`. Publish nothing. |

## What a run does

1. It stops unless the worktree is clean and `HEAD` is an ancestor of `origin/main`.
2. It builds the base image `localhost/forma-demo-base` when that image is absent.
3. It starts the container `forma-demo-run` from the base, with this repository mounted read-only.
4. It runs the hidden setup.
5. It runs the tape in VHS. ffmpeg reduces the GIF to 8 frames each second and keeps the colors in one palette of 256 colors.
6. It removes the container.
7. It runs the [checks](#checks). Then it replaces the GIF.

The base image holds the account `demo`, the prerequisites of [install.sh](../../../scripts/install.sh) and a warm Nix store.
The recorded snapshot is the newest day before today that the Arch Linux Archive holds. The packages of the image come from the day before it, so the snapshot never downgrades a package.
The image and the `forma-demo-pacman` volume stay after a run. Remove them to start from the stock image again:

```bash
podman rmi localhost/forma-demo-base
podman volume rm forma-demo-pacman
```

The hidden setup does these steps as `demo` on host `demo`:

1. It builds the `forma` of the recorded commit and creates the checkout with `forma install --checkout-only --role minimal`.
2. It commits [machine/container.nix](machine/container.nix), which turns off the features that a container cannot serve.
3. It runs `forma upgrade aur --yes` and commits `aur.lock`, because a deployment stops at an AUR package without an entry.
4. It runs `forma upgrade system`, which installs the base packages and deploys the plain machine.
5. It runs `forma plan`, which downloads the package databases that a first plan needs.
6. It commits [machine/demo.nix](machine/demo.nix) and its import in one commit.
7. It runs `forma build`, so the first recorded plan waits for no evaluation and no build.

So the recording shows the deployment of the `demo.nix` generation, and the build and the deployment of its removal.
The dependencies are in the warm store.

## Limits of the container

A container has no kernel of its own. These parts stand in for one, as in the [container test](../../development.md):

- A placeholder `/boot/initramfs-linux.img`, which `forma install` needs to accept the host.
- An empty module directory for the running kernel, which the kernel gate needs.

`container.nix` turns the kernel features off, so no recorded command reports kernel or initramfs state.
The first `forma upgrade system` reports the kernel and runs for minutes. So it stays in the hidden setup.

## Checks

The first, hidden line of the tape enters the container under `script`.
The transcript and the status file are on the host. When a check fails, the recorder publishes nothing.

- **Tape.** The hidden entry line comes first. Each visible typed line is a command of the story in `record.py`.
- **Clean trees.** The machine checkout has no uncommitted change before and after the tape.
- **Statuses.** Each command ended with its expected status. Only the second check of the file and the service fails, because both are gone.
- **Story.** The transcript holds each command with its expected output. Each plan lists exactly its expected change lines.
- **Identifiers.** The transcript, without terminal controls, holds none of the patterns below.
- **Budget.** The GIF is 1200x600, at most 45 seconds and at most 1.5 MB.

The identifier check searches for these patterns, with the account and the hostname of the maintainer:

- `-dirty`
- `/home/<account>` and `C:\Users\<account>`
- `<account>@` and `@<hostname>`
- An email address other than `git@<host>`

It has no exception list.
