# GitLab Runner

Public instance files expose a configured `#runnerctl` command even when deployment is disabled.

Forma locks [gitlab-runnerctl](https://github.com/abnertu/gitlab-runnerctl) at a commit of `main` for deployment and configured operator commands.

## Public configuration

Declare public instance files in the machine configuration:

```nix
services.gitlabRunner.configFiles = [
  ./runners/frontend.toml
  ./runners/dotnet.toml
];
```

Each filename identifies an instance. The first file's directory bounds all selected files, shared `extends` bases and relative CA certificates.
Keep dependencies within that directory. Forma copies only those public files and preserves their relative paths.
Never declare tokens, registration files or private keys. Read the [controller configuration format](https://github.com/abnertu/gitlab-runnerctl/blob/main/docs/configuration.md) for public TOML fields.

The configured package and app supply every declared file on every invocation. Flake checks validate the public configuration, also while `services.gitlabRunner.enable` is `false`.

```bash
nix run .#runnerctl -- validate
sudo nix run .#runnerctl -- status frontend
```

Disabled deployment does not capture the public-file closure of the Runners. It inspects Runner state only for the [withdrawal](#withdrawal) of an earlier deployment. Selecting the configured output or its configuration check evaluates that closure.

## Deployment

Enable the deployment of the Runners explicitly:

```nix
services.gitlabRunner.enable = true;
virtualization.enable = true;
virtualization.podman.enable = true;
```

Enabled deployment requires at least one instance file. The virtualization module owns shared Podman packages. The Runner module adds its remaining requirements.

Review `forma plan` before deployment. Routine `switch` rejects missing packages. Use `forma upgrade system` to install them before the Runners deploy.

Runner preflight inspects public policy without creating accounts, starting services or accessing registration contents.
Plans report unobserved runtime checks as deferred. `runnerctl reconcile` checks each instance again after the package step and before it changes the instance.

The controller owns service accounts, subordinate IDs, sockets, units, images, locks and recovery markers.
Forma runs declared instances in name order. Controller failures stop deployment before Home Manager activation.
An unreachable declared GitLab health endpoint fails the deployment. Registration absence does not skip deployment.

A declared CA uses the directory `/etc/containers/certs.d/<GitLab host>`.
If that directory exists with another owner, group or mode, preflight stops the deployment before any Runner change.
The error names the path, its metadata and the ways to correct it.

After you change the GitLab host or withdraw the CA, the next deployment removes the CA copies of the old host.
It keeps a copy or directory that the controller cannot prove to be its own. `forma plan` lists both cases.
Deploy a host change before you run `remove`. `remove` finds only the copies of the declared host.

## Runner role

Use `role = "runner"` on an existing Arch server or VM. This baseline enables Runner and Podman, with desktop and KVM tools disabled.
Machine defaults and ordinary definitions override the baseline. Disabling Podman while Runner remains enabled fails evaluation.

Supply host identity, an existing login account and public instance files in the machine configuration:

```nix
{ ... }:
{
  role = "runner";
  networking.hostname.name = "runner-host";
  deployment.username = "alice";
  users.users.alice = {
    homeDirectory = "/home/alice";
    stateVersion = "26.05";
    admin = true;
  };
  hardware.initramfs.images = [ "/boot/initramfs-linux.img" ];
  services.gitlabRunner.configFiles = [
    ./runners/frontend.toml
    ./runners/dotnet.toml
  ];
}
```

Prepare separate instance identities and nonoverlapping subordinate ranges in the public TOML files.
Use [installation](install.md) with repeated `--runner-config` flags to copy their public closure into a new machine checkout.
Review the plan before approving installation. `--yes` applies the plan and reconciles instances without registration.
Runner service accounts receive no Home Manager generation. The declared login account retains its home generation.

## Registration and recovery

Register each instance separately after GitLab becomes available:

```bash
sudo --preserve-env=GITLAB_RUNNER_TOKEN nix run .#runnerctl -- register frontend
sudo nix run .#runnerctl -- verify frontend
```

Supply tokens only through the controller's runtime interface. Forma never registers instances during deployment.
A switch shows each warning of a successful controller, with the name of its instance. Use `forma --verbose switch` for public controller diagnostics. Keep pending markers when a command fails. Correct the reported cause and rerun deployment.

## Withdrawal

When you remove an instance file from `configFiles`, the next deployment runs `purge` of the controller for that instance.
When you set `services.gitlabRunner.enable = false`, the next deployment runs `purge` for each recorded instance.
`forma uninstall` does the same. `forma plan` names each instance that goes.
A running job of the instance is lost. To prevent this, pause the runner in GitLab and wait for its jobs before you deploy.

For each instance, `purge` does these steps:

- It stops the Runner service and the Podman socket of the Runner account.
- It removes the job containers, running or stopped.
- It removes the user unit, the enablement links and the registration template.
- It removes the declared CA copies. It also removes the registry certificate directory that the controller created, if the directory holds nothing else.

Purge keeps the account with linger, the subordinate allocations, `config.toml` with the registration, images, volumes and caches.
Stopping the service can remove its temporary manager container. Purge keeps containers that the Runner did not create.
The runner stays registered in GitLab. Declare the instance again to start it with the same registration.

A failed purge stops the deployment. Correct the cause that it reports, then deploy again.
If it reports that the unit restarted or the manager still runs, run the same command again.
To continue without the purge, run `forma forget extension:gitlab-runner-<name>`. Forma then leaves the Runner as it is.

After you remove an instance file, `#runnerctl` no longer knows the instance.
To delete its account and data, use [`remove`](#removal) before you remove its file.

## Removal

`remove` deletes an instance completely:

- the GitLab runner;
- the CA copies;
- the subordinate allocations;
- linger;
- the account and its group;
- the home.

It runs as root and kills every process of the instance, including running containers.

```bash
sudo nix run .#runnerctl -- remove frontend
sudo nix run .#runnerctl -- remove frontend --yes
```

The first command previews the removal and exits with status 1.
If the second command fails, correct the cause that it reports.
Then repeat it until it prints `removed` or `unchanged`.
Use `--keep-gitlab` only after you confirm that the runner is gone in GitLab.
The [controller guide](https://github.com/abnertu/gitlab-runnerctl#usage) gives the removal order, refusals and retries.

Delete the declaration only after `remove` prints `removed` or `unchanged`.
`#runnerctl` knows only declared instances.
Delete the declaration before the next `forma switch` or `forma upgrade system`.
Otherwise deployment creates the account again.
A manual `runnerctl reconcile` of a declared instance also creates the account again.
When you remove the last instance, set `services.gitlabRunner.enable = false`.
Enabled deployment requires an instance file.

To remove an instance without a declaration, restore the deleted declaration without deploying.

1. Restore the instance file from Git history, with the same `uid` and `subordinate_id_start`.
2. Restore its `extends` base, its relative CA files and its `services.gitlabRunner.configFiles` entry.
3. Run `git add` on the restored files, so that Nix sees them.
4. Run `remove` as above, without a deployment.
5. Run `git rm -f` on only the files that the restore added.
6. Delete the restored `configFiles` entry.

Keep base files that other instances use.
`forma uninstall` keeps its contract and does not remove an instance.
