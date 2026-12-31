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
  adapter-manifests = pythonTest "adapter-manifests" {
    file = ./tests/check_manifests.py;
    python = adapterPython;
    inputs = {
      arch = ./.;
      system = ./system;
      runner = ../../modules/gitlab-runner;
      orchestration = "${dirOf arch-switch.program}/orchestration";
      config = "${arch-switch}/share/arch-switch/config.json";
      coreManifest = arch-switch.manifests.core;
      systemManifest = arch-switch.manifests.system;
      aiManifest = arch-switch.manifests.ai;
      inherit runnerManifest;
      inherit (etcPaths) etcReserved textPaths;
      dropins = (import ./system/dropins.nix).names;
    };
  };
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
