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
  adapterPython ? pkgs.python3,
  ...
}:
let
  inherit (pkgs) lib;
  inherit (import ../../checks/lib.nix { inherit inputs lib; }) testModules;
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
  grubPolicy = pkgs.writeText "grub-test-policy.json" (
    builtins.toJSON {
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
    }
  );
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
  core-tests =
    pkgs.runCommand "core-tests"
      {
        nativeBuildInputs = [ adapterPython ];
        PYTHONPATH = testModules;
      }
      ''
        SWITCH_SOURCE=${arch-switch.program} COMMON_SOURCE=${commonSource} \
          python ${./.}/core/tests/test_core.py ${grubPolicy}
        touch "$out"
      '';
  system-settings-tests =
    pkgs.runCommand "system-settings-tests"
      {
        nativeBuildInputs = [ adapterPython ];
        PYTHONPATH = testModules;
      }
      ''
        COMMON_SOURCE=${commonSource} python ${./system}/tests/test_system.py
        touch "$out"
      '';
  # The packaged wrapper: root only, the real terminal and root, and the
  # fixture's hotspot.
  hotspot-prepare-interface = pkgs.runCommand "hotspot-prepare-interface" { } ''
    if ${hotspot-prepare}/bin/hotspot-prepare >out 2>err; then exit 1; fi
    grep -Fq 'run hotspot-prepare as root' err
    touch "$out"
  '';
  hotspot-prepare-tests =
    pkgs.runCommand "hotspot-prepare-tests"
      {
        nativeBuildInputs = [ (pkgs.python3.withPackages (python: [ python.pygobject3 ])) ];
        PYTHONPATH = testModules;
        GI_TYPELIB_PATH = "${pkgs.glib.out}/lib/girepository-1.0";
      }
      ''
        python ${./system}/tests/test_prepare_hotspot.py ${adapterPython}/bin/python3 ${./system}/prepare_hotspot.py
        touch "$out"
      '';
  ai-services-tests =
    pkgs.runCommand "ai-services-tests" { nativeBuildInputs = [ adapterPython ]; }
      ''
        python ${./ai}/tests/test_ai.py ${./.}/group.py ${arch-switch.manifests.ai} \
          ${aiChanged} ${aiWithoutProxy} ${aiUndeclared} ${./ai/package-caddy.Caddyfile}
        python ${./ai}/tests/test_dmem_guard.py ${./ai}/dmem_guard.py
        touch "$out"
      '';
  ai-router-tests =
    pkgs.runCommand "ai-router-tests"
      { nativeBuildInputs = [ (pkgs.python3.withPackages (python: [ python.jinja2 ])) ]; }
      ''
        python ${../../modules/ai}/tests/test_chat_template.py
        python ${../../modules/ai}/tests/test_router.py ${llamaSwap}/bin/llama-swap
        touch "$out"
      '';
  llama-prepare-interface =
    pkgs.runCommand "llama-prepare-interface" { nativeBuildInputs = [ adapterPython ]; }
      ''
        if ${llama-prepare}/bin/llama-prepare --model-only >out 2>err; then exit 1; fi
        grep -Fq 'run llama-prepare as root' err
        python ${../../modules/ai/tests/test_prepare.py} ${llama-prepare.program}
        touch "$out"
      '';
  arch-switch-tests =
    pkgs.runCommand "arch-switch-tests"
      {
        nativeBuildInputs = [
          adapterPython
          pkgs.curl
        ];
        PYTHONPATH = testModules;
      }
      ''
        # The fake deployments call fsync for each file, so they run in memory.
        export TMPDIR=/dev/shm
        # The lifecycle tests load the set-up of test_arch_switch.py too.
        export MAKEPKG_DOWNLOAD=${./makepkg_download.py}
        CORE_SOURCE=${./core} python ${./tests}/test_arch_switch.py ${arch-switch.program}
        python ${./tests}/test_optional_lifecycle.py ${arch-switch} ${extensionPurgeSwitch} ${arch-switch.program}
        touch "$out"
      '';
}
