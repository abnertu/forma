# AGENTS Instructions

Forma builds one typed Nix policy into the deployment of an Arch Linux or NixOS machine. Operators run it on their own live machines.

## Scope

- Build only the parts that the user named. A part is a command, an option, a package, a tool or a guide.
- Write each part that a review finding or your own idea asks for as a question to the user. Do not build it. A project otherwise grows beyond its purpose.

## Secrets

- Never read or print secrets or mutable application data. Secrets include credentials, private keys, password stores, registration tokens and Noctalia keys.
- Keep them out of Git, derivations, command arguments, logs and error messages.
- Use fake values in tests and fixtures.
- Adopted originals can hold secrets. Never print, log or copy them outside `/var/lib/nix-config/arch/adopted/`.

## Git

- Write commits in [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) format: `type(scope): summary`. Use the imperative.
- Start the type, the scope and the description in lowercase. Keep the case of code identifiers and proper nouns.
- For a non-trivial change, write a commit body that explains why.
- git-cliff builds `CHANGELOG.md` from these messages, so operators read the summary.
- Adopt a dependency release that operators notice with `fix` or `feat`. git-cliff skips `chore`, so the changelog would hide the change.
- Mark a breaking change with `!` and a `BREAKING CHANGE:` footer.
- Author commits as the user alone. Add no agent trailers or links, such as `Co-Authored-By` or a session URL.
- Commit validated work as the plan progresses.
- Before you push, squash related commits of one unit into one commit to keep the history clean.
- Keep unrelated changes in separate commits.
- Push only after the user approves that push. A push is public and starts pipelines.
- Update Flake Lock is the one exception. It commits as `github-actions[bot]` and pushes a tested update to `main` without approval.

## Tests

- Add a test to the repo only when it guards behavior that no existing test covers.
- The test must fail when that behavior breaks. Weigh this before you add each test. A test that cannot fail hides the break that it claims to guard.
- Behavior changes and repository contracts usually qualify. Value changes, package additions and documentation usually do not.
- A reproducible bug fix gets a regression test.
- Run throwaway tests freely to check your work.
- Keep throwaway tests out of the repo unless they meet the bar above.
- Test the engine in host-engine. A test here covers what Forma adds: its phases and their order, its declarations and its own resources.
- Tests exercise behavior through the real entry point. They use temporary roots, fake native commands or isolated VMs.
- Delete a test that does one of these:
  - Restates values copied from source: defaults, package lists, flags, recipe names or help text.
  - Searches source text instead of running it.
  - Compares a generated value with the expression that produced it.
  - Repeats the assertion of another test.

## CI

- Keep a CI check only when it catches a concrete failure that no existing check covers.
- Identify that failure before you add or keep the check.
- Apply the test rules to CI checks too.
- Run the repo's entry points against real inputs or isolated fixtures.
- Reject duplicate checks, source-text assertions, copied inventories and checks that only prove that a command or file exists. Such a check adds run time and catches no failure.
- Name CI files in kebab-case by purpose, such as `deploy-production.yml`.
- Keep reserved host filenames, including `.gitlab-ci.yml`.
- Name workflows in Title Case, such as `Deploy Production`.
- Keep the repository name out of workflow names.
- Name the workflow that validates the whole repository by its action alone, such as `Validate`.
- Name job IDs in snake_case, such as `build_image`.
- Start each GitHub step name with a verb, such as `Install Dependencies` or `Run Tests`.
- Preserve proper nouns and code identifiers when applying case.
- Prefer a specific purpose, such as `deploy-production.yml`, over a vague name, such as `production.yml`.
- Omit redundant host or artifact words, as in `github-action-build.yml` and `build-workflow.yml`.
- Name each workflow, job and step by its target and action.
- Keep job display names unique within the repository. Required checks select a job by its name.
- Update dispatch references, dependencies, release gates, required check contexts and badges together when renaming CI artifacts.
- Propagate command failures.
- Count a missing prerequisite or skipped required coverage as a failure. A skipped check otherwise reports success.
- After you change these rules, audit the repo against them.
- Validate changes locally. Then verify the required CI on the pushed commit. The CI environment differs from the local one.
- Set a time limit for each job with `timeout-minutes`. A hung job otherwise holds a runner until the host limit.
- Lock each external input of a check, as `checks/arch.json` does. Then a result changes only with a commit.
- Give each download in scripts and CI a time limit and a retry. One lost connection otherwise fails the whole run.
- Run the checks in a workflow on `pull_request` and on `push` to `main`.
- In a workflow with a `paths` filter, include each local action and each reusable workflow that the workflow uses. A change to one of them then starts the workflow.
- A release builds each check fresh. A reused result is no second run.
- A tag pipeline uses the CI config of the tagged commit. Merge a CI change to `main` before you tag.
- Report each uncovered contract and each unavailable check.

## Docs

- Keep each doc concise and plain. Each sentence must carry information.
- Write only general rules in `AGENTS.md`. A general rule changes how an agent does later, unrelated tasks.
- Record a fact about one place or one failure at its source: a code comment, a test, a commit body, an ADR or an issue.
- Generate a reference for options, commands and an API from the code. Write Markdown by hand only for content that no declaration holds. A hand-copied table goes stale.
- Give the reason of a rule in the same list item, when an agent cannot derive it. The reason decides the cases that the rule does not name.
- Start a section of rules with a lead paragraph only when its rules share one reason or one principle. State it in one to three descriptions.
- Write no instruction in a lead. Write each rule as a list item, one rule for each item.
- A lead must decide a case that no item names. Delete a lead for which you can name no such case.
- State only what a reader can check in the code, a test, a measurement or a source. Describe a planned feature as planned.
- Leave out praise words, such as `powerful` or `seamless`. Use `all`, `each` and `never` in a claim only when the code enforces it.
- Use the word that a developer with English as a second language knows. Explain a term of the project once, at its first use.
- Write English docs in US English. Follow these rules of [ASD-STE100](https://www.asd-ste100.org/), but not its dictionary:
  - Give one instruction in each sentence.
  - Write instructions in the imperative and in the active voice.
  - Use one word for one meaning, and one meaning for one word.
  - An instruction has 20 words or fewer. A description has 25 words or fewer.
- Review each sentence over these limits. Split it if it holds more than one instruction or fact.
- Use a numbered list for three or more instructions in a fixed order, also across sentences.
- Write a set of full-sentence items, or of more than five items, as a bullet list. Otherwise, the set can stay in one sentence, even when the sentence is over the limits.
- Read [CONTEXT.md](CONTEXT.md) before you change composition or move ownership. It holds the composition model and its boundary table.
- Read the relevant [operator guide](docs/) before you change a feature.
- Read [docs/development.md](docs/development.md) before you change a check, a workflow or a locked CI input.
- Read the [recorder guide](docs/assets/demo/README.md) before you record the demos of the README.
- Write all documentation in English.
- Write any future non-English doc in two passes:
  1. Write an English draft to these rules.
  2. Translate the draft:
     1. Keep its sentence boundaries and one term for each concept.
     2. Keep commands, paths and code unchanged.
     3. Use the natural word order of the target language.
- Write for an operator: state behavior, commands and limits.
- Leave out background, repetition and all that the code or `--help` already says.
- When public behavior changes, update the relevant guide.
- Keep agent constraints in this file and operator procedures in the feature guides.
- When you edit the presentation of release history or measured benchmark data, keep the data.

## Ownership

A feature module states what it needs through platform-neutral options, and its packages through `packageInventory`. The platform consumes the merged result. A resource with two owners has two sources of truth, and one of them goes stale.

- Assign one owner to each resource.
- Keep real machines in separate flakes.
- Use `checks/fixtures` for this repository's machine outputs.
- Register each feature once in `modules/default.nix`: its policy module, its per-account switches and its gated home parts.
- Home modules read the machine through `formaConfig` and the account through `user`.
- Keep shared home infrastructure in `lib/home/`.
- Put shared options in `lib/configuration-options.nix`. Put feature options in the feature's `module.nix`.
- Express single-value rules as option types.
- Express cross-field rules as entries in `lib/configuration-assertions.nix`.
- Declare each derived value as a read-only internal option in the feature module that owns it. Homes and platforms read it from the configuration.
- Use a feature `interface.nix` only when the feature needs a separate validation evaluation, as AI does.
- Use `lib.mkDefault` for baselines. Ordinary user definitions override them. Never use import order for precedence.
- Keep registries explicit. Package and service inventories live in their owning Nix source.
- Declare each Arch adapter manifest as a `TypedDict` in `schema.py` or in the single-file adapter.
- Describe the native resources of a feature in Nix, and let `host_engine.resources` of [host-engine](https://github.com/abnertu/host-engine) converge them. Add a resource type there before you write an adapter for one feature.
- Take styles and the color decision from `host_engine.output` in Python, and from `lib/cli/output.sh` in Bash.
- Forma writes the input of the engine. Its input states results, never steps, conditions or commands.
- Validate manifest keys at the adapter entry point. The `adapter-manifests` check validates generated manifests to prevent drift between Nix and Python.
- Use pyright strict for production Python. Add `# pyright: standard` to each test file.
- Nix generates static, public policy.
- Python adapters and orchestration (`arch-switch`, `forma`, `llama-prepare`, `hotspot-prepare`) do only safe live-state reconciliation, validation and recovery.
- Use Bash only for thin entry points: the deployment wrapper, home switch, the start of the desktop session, the install script and the container test.
- Keep secrets, runtime receipts, registration tokens and mutable data outside derivations.
- Host state keeps the `nix-config` namespace, so existing machines need no migration. The namespace covers `/var/lib/nix-config`, `60-nix-config.conf` drop-ins, `# BEGIN nix-config` blocks and receipts.
- New persistent identifiers use the `nix-config` namespace too. `forma` names only the project, its command and state without history.
- On Arch, human accounts exist before deployment. On NixOS, the platform declares them.
- Modules and machines own service accounts through `users.systemUsers` and `users.groups`. Service accounts get no home composition.
- Keep the Home Manager `stateVersion` fixed through routine updates.

## Deployment contracts

One configuration gives the same effect on Arch and NixOS, so each rule below holds on both platforms. An operator relies on two results: the machine matches the declaration, and a removed declaration takes its changes back. Where Forma cannot restore the earlier state, it keeps what is there: data, credentials, an account, an edit of the operator.

- Each deployment makes every resource that Forma manages match the declaration, including removals.
- Packages converge only in `forma upgrade system`. A routine switch stops while a declared package is missing. `forma plan` lists pending removals.
- An optional module whose preparation never completed skips as `not ready`.
- A withdrawn resource is one that the declaration no longer holds. It returns to its state before Forma.
- `forma plan` lists each change before it happens.
- A withdrawal that would destroy something beyond recovery disables the resource or leaves management instead.
- Forma leaves data, credentials and runtime state alone.
- `forma uninstall` is the exit from Forma on Arch. It withdraws everything as an empty declaration would, then drops Forma's records. Day-to-day changes use declarations, never purge.
- Uninstall leaves no system generation to roll back to. So it keeps the package of an account's login shell and the `wheel` membership. It leaves the home as NixOS does when a Home Manager declaration goes away: the files stay, and `forma` can deploy again.
- The deployment artifact embeds the exact Home Manager activation package.
- Complete Arch convergence before activating the embedded home generation. Never evaluate a home again at runtime.
- The two stages share no rollback transaction.
- Stop immediately on each of these core errors:
  - Invalid receipts.
  - Checksum drift.
  - Ownership conflicts.
  - Missing declared core hardware.
  - Command failures.
  - Runtime drift, including a readiness change after preflight.
- Preserve kernel gates, locks and pending markers.
- Leave unchanged files and healthy services untouched.
- Failure diagnostics keep stdout, stderr and partial timeout output, with secrets redacted.
- `--verbose` reaches Nix, Home Manager and privileged adapters.
- A withdrawn `environment.etc` entry removes the file that Forma created, or restores the adopted original.
- A withdrawn authored unit stops, is disabled and goes away. A withdrawn packaged unit returns to its enabled and active state before Forma.
- A removed extension runs its recorded purge phase when it opted in with `purge = true`. An extension without a purge phase only leaves management, because Forma cannot revert machine code.
- Withdrawn group memberships, file capabilities, sysctl keys, kernel modules, the repository and the AI services return to their state before Forma. `wheel` stays, because removing it can lock the operator out of sudo.
- A withdrawn service account is disabled and stays, so its UID is never reused. Withdrawn system groups stay. Forma drops their records and their sysusers lines.
- `--update` builds each AUR package at its `aur.lock` commit. A declared AUR package without an entry stops the update.
- `aur.lock` moves only after an operator review or `--yes`.
- `--update` removes a withdrawn package that Forma installed. A package that existed before Forma stays. A package that another package needs stays as a dependency.
- A declared package that existed as a dependency is explicit while declared. Its withdrawal marks it as a dependency again.
- A removed extension purges, then each resource group withdraws. Both run after all preflights and before packages and core change.
- Record the intent and each receipt record before its native change, and clear the intent after success. A crash in between then leaves a record that withdrawal can revert.
- A withdrawn file that changed since Forma wrote it stops the deployment, so an operator edit is never lost. `forma forget` leaves it unmanaged.
- `--uninstall` runs the withdrawal path and skips Home Manager. It removes the packages that Forma installed. It keeps accounts, registrations and mutable data.
- Deployment does no directory backups or garbage collection. It saves only the originals of adopted files.
- Keep backward compatibility out of the code, including messages about an old name. A host of an older version uninstalls with that version first.
- Verify the prepared AI source selector, build receipt, and each model identity and checksum before services converge.
- Prepared binaries and models live outside the store.
- llama-swap, llama-server and Caddy bind only to loopback.

## Desktop

- Use UWSM as the Hyprland entry point.
- Assign one startup owner to each application.
- On a desktop, the `login` keyring of gnome-keyring owns the credentials of applications and of Git. Pass is an option.
- Never read the items of a keyring or their labels.
- Some applications rewrite their settings. Declare settings read-only when changes are rare and deliberate, as with fcitx5.
- For settings changed through the GUI, such as Noctalia, keep a reviewed snapshot with capture. Let `forma checkhealth` report drift.
- Never capture or commit automatically.
- Keep the bundled Hyprland source under its feature. Keep Neovim as a pinned flake input. Keep source worktrees outside managed runtime paths.
- For local worktrees, use `development.hyprlandPath` or `development.neovimPath`.

## Releases

- Version releases with [Semantic Versioning 2.0.0](https://semver.org/). `VERSION` holds the version that `forma --version` reports.
- Name each release tag `vX.Y.Z`.
- In 0.x, a change that breaks configuration or CLI compatibility bumps the minor version.
- Before 1.0.0, write no migration guide and keep no compatibility. Release 1.0.0 when the declarative contracts are stable.
- From 1.0.0, each breaking change needs a migration guide in the docs.
- Mark its commit as breaking (`type(scope)!:` or a `BREAKING CHANGE:` footer). Then git-cliff flags it in the changelog.
- `just release X.Y.Z` writes `VERSION`, adds git-cliff notes to the top of `CHANGELOG.md`, commits and tags locally. Keep the format of the changelog.
- Raise the version when a plan is complete or when a change is breaking. The version, the changelog and the tag go on without a release.
- For now, a pushed tag publishes nothing. The user asks for a release. Then start `Publish Release` on the tag: `gh workflow run publish-release.yml --ref vX.Y.Z`.
- Push `main` and the tag together, with `git push --atomic origin main vX.Y.Z`. `Publish Release` runs the gates itself when it starts by hand on the tag, so the tag needs no earlier pipeline.

## Validation

- Load the `code-quality` skill before you change code.
- Prove a result on the program that the user runs, in its version. A test with another copy can pass while the program of the user fails.
- Format changed files with `just fmt <files>`. It covers each language of the repo.
- `scripts/source_files.py` lists the formatter and the linter of each language. Add a new file type there, or to its list of files without a tool.
- `scripts/blank-lines.py` is a copy of the file in that skill. Change it there first.
- Run `just docs` after you change an option declaration, `forma --help`, the package catalog or an inventory. An option declaration covers its name, type, default, example and description.
- `just check-fast` runs the `docs-reference` check, which fails while `docs/reference/` is stale.
- For composition, adapter or test changes, run these from the repo root:

  ```bash
  just check-fast
  just check
  just build
  git diff --check
  ```

- Run a heavy Nix build in its own scope with a memory limit: `systemd-run --user --scope -q -p MemoryMax=8G nix …`. A build that runs out of memory otherwise kills the terminal and the agent in it.
- Run one heavy Nix build at a time.
- To verify a change against a real machine, build or plan from its machine flake. Use `forma --override-input forma path:<this checkout>`. Never commit that override. These commands build without activation.
- Keep large files, such as disk images, out of the checkout, also in ignored directories. A `path:` reference copies the whole directory into the Nix store on each change.
- For deployment or adapter changes, also run `just container-test` when podman is available. It deploys into a disposable container, never into the host.
- Deployment, preparation, registration, package installation and service operations change live state. Get the user's go-ahead before them.
- For documentation-only edits, run `nix build .#checks.x86_64-linux.{source-format,source-lint}` and `git diff --check`. The source lint checks relative links and anchors.
