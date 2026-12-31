# CLI reference

Generated from `forma --help` by `just docs`. Do not edit it.

```text
usage: forma [--dir PATH] [--override-input INPUT REF]... [--verbose] <command> [arguments]

Setup
  install [OPTIONS]        write configuration.nix for this machine, then plan and upgrade system
                           --user NAME --hostname NAME --role minimal|workstation|runner
                           --runner-config FILE (repeat for each runner instance)
                           --timezone ZONE --locale LOCALE --yes --force --checkout-only
                           --yes also locks each AUR package at the AUR head without a review
                           --snapshot DATE locks the Arch Linux Archive date (default: the newest day before today)
                           --checkout-only creates the machine checkout without planning or deploying
                           --forma-input REF sets the Forma input of a new machine flake (default: main)
  install --repo URL [--yes]
                           clone the machine repository, refresh its Forma input, then plan and upgrade system

Deployment
  plan                     show what switch would change; changes nothing
  switch                   make Arch match the policy, then activate the home generation
  upgrade system           review AUR changes, move arch.snapshot to the newest archived day, then switch and upgrade packages
                           without a terminal, AUR changes wait for forma upgrade aur
  upgrade self [--yes]     lock the newest commit of the checkout's Forma input, plan, then switch
  upgrade aur [--yes]      review each AUR change, then move aur.lock to the accepted heads; installs nothing
                           --yes accepts each change without a question
  uninstall                stop managing this Arch machine; withdraw what Forma manages
  forget KIND:NAME         leave one drifted record unmanaged; changes no file

Inspection
  status                   checkout, last switch, home generation, pending work
  checkhealth              report problems that need attention; changes nothing
  packages [--json]        list declared, unmanaged and duplicate packages; changes nothing
                           --json prints the report as one JSON object
  changes [--since TIME]   package changes since the last update (or TIME)
  generations              list system generations
  rollback [GENERATION]    switch to an earlier system generation with its home

Source
  check                    run every flake check
  build                    build the deployment without activating

Features
  ai prepare [build|model] prepare the pinned llama.cpp build and models
  hotspot prepare          create the declared hotspot connection
  noctalia ACTION [ARGS]   ACTION: capture, deploy

The checkout is --dir, else $FORMA_DIR, else ~/.config/forma.
--override-input reaches every Nix evaluation, for example to try a local
Forma checkout: forma --override-input forma path:$HOME/codebase/forma switch
```
