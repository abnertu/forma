# Arch platform checks: adapter manifests and tests, the system-settings
# interface, AI tools and the arch-switch tests.
{
  pkgs,
  inputs,
  arch-switch,
  # The AI group with other settings, without its proxy, and empty.
  aiChanged,
  aiWithoutProxy,
  aiUndeclared,
  extensionPurgeSwitch,
  runnerManifest,
  # The fixture's arch.etcReserved and arch.textPaths.
  etcPaths,
  llama-prepare,
  hotspot-prepare,
  pythonTest,
  adapterPython ? pkgs.python3,
  ...
}:
let
  inherit (pkgs) lib;
  # test_optional_lifecycle.py loads the set-up of test_arch_switch.py, and with it
  # these inputs.
  switchInputs = {
    switch = arch-switch.program;
    core = ./core;
    download = ./makepkg_download.py;
  };
  # The fake deployments call fsync for each file, so they run in memory.
  inMemory = "export TMPDIR=/dev/shm";
  # The CLI's pending-work reader, for the marker contract of the adapters.
  commonSource = ../../lib/cli/forma/forma/common.py;
  llamaSwap = import ../../modules/ai/llama-swap.nix { inherit inputs pkgs; };
  grubParameters = [
    "fbcon=nodefer"
    "udev.log_level=info"
  ];
  grubPassword = {
    user = "owner";
    hashFile = "/etc/nix-config-secrets/grub-password";
  };
  grubPolicy = {
    parameters = grubParameters;
    entry =
      lib.head
        (import ./core/grub.nix {
          inherit lib;
          parameters = grubParameters;
        }).entries;
    password = grubPassword;
    passwordEntry =
      lib.head
        (import ./core/grub.nix {
          inherit lib;
          password = grubPassword;
        }).entries;
  };
in
{
  # Nix and the adapters agree on every manifest's keys.
  adapter-manifests =
    pkgs.runCommand "adapter-manifests" { nativeBuildInputs = [ adapterPython ]; }
      ''
        python - <<'PY'
        import importlib.util
        import json
        import re
        import sys

        def load(path, name):
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        from host_engine import resources, validate

        for directory, schema, manifest in (
            ("${./.}/core", "CoreRequest", "${arch-switch.manifests.core}"),
            ("${./system}", "SystemRequest", "${arch-switch.manifests.system}"),
            ("${../../modules/gitlab-runner}", "Manifest", "${runnerManifest}"),
            ("${dirOf arch-switch.program}/orchestration", "Config", "${arch-switch}/share/arch-switch/config.json"),
        ):
            data = json.load(open(manifest))
            entry = {"Manifest": "/adapter.py", "Config": "/config.py"}.get(schema, "/schema.py")
            module = load(directory + entry, schema)
            validate(getattr(module, schema), data, manifest)
            # Nested entries that a typed list carries; validate checks top-level keys.
            if schema == "Config":
                for entry in data["patched"]:
                    validate(module.Patched, entry, manifest + " patched")
                for entry in data["groups"]:
                    validate(module.Group, entry, manifest + " groups")

        manifest = "${arch-switch.manifests.ai}"
        data = json.load(open(manifest))
        validate(resources.GroupRequest, data, manifest)
        validate(resources.Assets, data["assets"], manifest + " assets")
        for key, kind in (
            ("etc", resources.EtcEntry), ("units", resources.UnitEntry),
            ("checks", resources.Check), ("serve", resources.Route),
        ):
            for entry in data[key]:
                validate(kind, entry, f"{manifest} {key}")

        # Each /etc file that the core and system adapters write is reserved,
        # and each drop-in directory that they read is a text path.
        # Each adapter imports its own sibling modules, such as schema. Core also
        # imports the owner beside its directory.
        sys.path[0] = "${./.}"
        sys.path.insert(0, "${./.}/core")
        accounts = load("${./.}/core/accounts.py", "accounts")
        grub = load("${./.}/core/grub.py", "grub")
        grubpassword = load("${./.}/core/grubpassword.py", "grubpassword")
        store = load("${./.}/core/store.py", "store")
        receipts = load("${./.}/core/receipts.py", "receipts")
        sys.path[0] = "${./system}"
        sys.modules.pop("schema", None)
        system = load("${./system}/runtime.py", "system_runtime")
        paths = json.load(open("${etcPaths}"))
        names = json.loads('${builtins.toJSON (import ./system/dropins.nix).names}')
        drop = [system.dropin_path(name) for name in names]

        def missing(path, entries):
            name = path.removeprefix("/etc/")
            return not any(
                name == entry or entry.endswith("/") and name.startswith(entry)
                for entry in entries
            )

        failed = [
            f"arch.etcReserved lacks {path}"
            for path in (
                store.PACMAN_CONF, receipts.NIX_CONF,
                accounts.SYSUSERS, grub.DROPIN, grubpassword.DROPIN, system.VCONSOLE,
                system.LOCALE_GEN, system.LOCALE_CONF, system.HOSTNAME,
            )
            if missing(path, paths["etcReserved"])
        ] + [
            f"arch.textPaths lacks {path.rpartition('/')[0]}"
            for path in (*drop, system.TRIM_DROPIN)
            if missing(path.rpartition("/")[0], paths["textPaths"])
        ]
        # The core adapter reads the settings block's file by its own name.
        blocks = json.load(open("${arch-switch.manifests.core}"))["blocks"]
        if not any(
            block["name"] == "settings" and block["path"] == receipts.NIX_CONF
            for block in blocks
        ):
            failed.append(f"core manifest settings block is not at {receipts.NIX_CONF}")
        # The engine starts a packet filter before it withdraws the old one. It
        # knows the unit by its text, and the files of the unit by reloadFiles.
        core = json.load(open("${arch-switch.manifests.core}"))
        texts = {
            entry["unit"]: entry["text"]
            for entry in core["etc"] if entry["unit"] and not entry["dropin"]
        }
        units = {unit["name"]: unit for unit in core["units"]}
        filters = [
            name for name, unit in units.items()
            if unit["start"]
            and "network-pre.target" in resources.named_units(texts.get(name), "Before")
        ]
        if not filters:
            failed.append("no declared unit of the core manifest is a packet filter")
        for name in filters:
            fallbacks = resources.named_units(texts[name], "OnFailure")
            if not fallbacks:
                failed.append(f"the packet filter {name} has no OnFailure unit")
            for reader in (name, *sorted(fallbacks)):
                loads = set(re.findall(r"/etc/(\S+)", texts[reader]))
                if not loads or not loads <= set(units[reader]["reloadFiles"]):
                    failed.append(f"{reader} loads files that reloadFiles does not name")
        if failed:
            sys.exit("\n".join(failed))
        PY
        touch "$out"
      '';
  system-settings-interface =
    assert import ./system/tests/interface.nix {
      inherit inputs;
      inherit (pkgs) lib;
    };
    pkgs.writeText "system-settings-interface" "passed";
  # The tests of the engine, on the Python and the nixpkgs that Forma deploys.
  # The CI of host-engine runs them on its own nixpkgs only.
  inherit (inputs.host-engine.checks.${pkgs.stdenv.hostPlatform.system}) resources-tests;
  core-tests = pythonTest "core-tests" {
    file = "${./.}/core/tests/test_core.py";
    python = adapterPython;
    inputs = {
      switch = arch-switch.program;
      common = commonSource;
      grub = grubPolicy;
    };
  };
  system-settings-tests = pythonTest "system-settings-tests" {
    file = "${./system}/tests/test_system.py";
    python = adapterPython;
    inputs.common = commonSource;
  };
  # The packaged wrapper: root only, the real terminal and root, and the
  # fixture's hotspot.
  hotspot-prepare-interface = pkgs.runCommand "hotspot-prepare-interface" { } ''
    if ${hotspot-prepare}/bin/hotspot-prepare >out 2>err; then exit 1; fi
    grep -Fq 'run hotspot-prepare as root' err
    touch "$out"
  '';
  hotspot-prepare-tests = pythonTest "hotspot-prepare-tests" {
    file = "${./system}/tests/test_prepare_hotspot.py";
    python = pkgs.python3.withPackages (python: [ python.pygobject3 ]);
    setup = "export GI_TYPELIB_PATH=${pkgs.glib.out}/lib/girepository-1.0";
    inputs = {
      python = "${adapterPython}/bin/python3";
      prepare = "${./system}/prepare_hotspot.py";
    };
  };
  ai-services-tests = pythonTest "ai-services-tests" {
    file = "${./ai}/tests/test_ai.py";
    python = adapterPython;
    inputs = {
      adapter = "${./.}/group.py";
      group = arch-switch.manifests.ai;
      changed = aiChanged;
      withoutProxy = aiWithoutProxy;
      undeclared = aiUndeclared;
      packageCaddyfile = ./ai/package-caddy.Caddyfile;
    };
  };
  dmem-guard-tests = pythonTest "dmem-guard-tests" {
    file = ./ai/tests/test_dmem_guard.py;
    inputs.guard = ./ai/dmem_guard.py;
  };
  ai-router-tests = pythonTest "ai-router-tests" {
    file = ../../modules/ai/tests/test_router.py;
    inputs.llamaSwap = "${llamaSwap}/bin/llama-swap";
  };
  chat-template-tests = pythonTest "chat-template-tests" {
    file = ../../modules/ai/tests/test_chat_template.py;
    python = pkgs.python3.withPackages (python: [ python.jinja2 ]);
    inputs.template = ../../modules/ai/templates/qwen3.5.jinja;
  };
  llama-prepare-interface = pythonTest "llama-prepare-interface" {
    file = ../../modules/ai/tests/test_prepare.py;
    python = adapterPython;
    setup = ''
      if ${llama-prepare}/bin/llama-prepare --model-only >out 2>err; then exit 1; fi
      grep -Fq 'run llama-prepare as root' err
    '';
    inputs.prepare = llama-prepare.program;
  };
  arch-switch-tests = pythonTest "arch-switch-tests" {
    file = "${./tests}/test_arch_switch.py";
    python = adapterPython;
    packages = [ pkgs.curl ];
    setup = inMemory;
    inputs = switchInputs;
  };
  optional-lifecycle-tests = pythonTest "optional-lifecycle-tests" {
    file = "${./tests}/test_optional_lifecycle.py";
    python = adapterPython;
    setup = inMemory;
    inputs = switchInputs // {
      withoutPurge = arch-switch;
      withPurge = extensionPurgeSwitch;
    };
  };
}
