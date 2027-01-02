# Forma inputs, public machine-flake API, fixture outputs and repository checks.
{
  description = "Declare an Arch Linux or NixOS machine in one typed Nix policy. Forma applies it, and undoes what you remove from it.";
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    # The NixOS desktop stack, at the versions that the bundled configuration targets.
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";

    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    nvim-config = {
      url = "github:abnertu/orbit.nvim";
      flake = false;
    };

    herdr-compose = {
      url = "github:abnertu/herdr-compose";
      flake = false;
    };

    matt-pocock-skills = {
      url = "github:mattpocock/skills";
      flake = false;
    };

    obsidian-skills = {
      url = "github:kepano/obsidian-skills";
      flake = false;
    };

    vercel-skills = {
      url = "github:vercel-labs/skills";
      flake = false;
    };

    abnertu-skills = {
      url = "github:abnertu/skills";
      flake = false;
    };

    host-engine = {
      url = "github:abnertu/host-engine";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    gitlab-runner = {
      url = "github:abnertu/gitlab-runnerctl";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.host-engine.follows = "host-engine";
    };

    # It keeps its own nixpkgs, with which its gates run.
    cifra.url = "github:abnertu/cifra";
  };

  outputs =
    inputs:
    let
      mkFlake = import ./lib/mk-flake.nix { inherit inputs; };
      inherit (inputs.nixpkgs) lib;
      system = "x86_64-linux";
      pkgs = inputs.nixpkgs.legacyPackages.${system};
      hostEngine = inputs.host-engine.packages.${system}.host-engine;
      adapterPython = inputs.host-engine.packages.${system}.adapterPython;
      # Checks and the container test use the fixture machine, which enables
      # every feature, so they never depend on any real machine's configuration.
      fixture = ./checks/fixtures/configuration.nix;
      # The fixture also supplies this flake's machine outputs (#forma,
      # #deployment): the shape every machine flake has, and what CI builds.
      machine = mkFlake { modules = [ fixture ]; };
      machinePackages = machine.packages.${system};
      home = machine.homeConfigurations."fixture@fixture";
      forma = import ./lib/cli/forma { inherit lib pkgs hostEngine; };
      # `name: { file, inputs, ... }:` the check of one Python test file.
      fixtures = import ./checks/lib.nix { inherit inputs lib; };
      pythonTest = fixtures.pythonTest pkgs;
      runnerFixture = import ./modules/gitlab-runner/tests/integration.nix {
        inherit
          inputs
          pkgs
          adapterPython
          pythonTest
          ;
      };
      # Synthetic guest apps and registry values for the provisioner test.
      guestFixture =
        (import ./lib/eval-configuration.nix {
          inherit lib inputs;
          modules = [
            fixture
            ./checks/fixtures/winboat-guest.nix
          ];
        }).checked;
      # Disables hardware and kernel features a rootless container cannot provide.
      container = mkFlake {
        modules = [
          fixture
          ./checks/container/configuration.nix
          ./checks/container/arch.nix
          ./checks/container/package.nix
          ./checks/parity/first.nix
        ];
      };
      containerConfiguration = container.lib.configuration;
      # The container configuration with some declarations withdrawn.
      containerWithdrawn = mkFlake {
        modules = [
          fixture
          ./checks/container/configuration.nix
          ./checks/container/arch.nix
          ./checks/container/withdrawn.nix
        ];
      };
      # Generated references and the mascot; `just docs` copies them under docs/.
      docs = pkgs.runCommand "forma-docs" { } ''
        mkdir -p "$out/reference"
        cp ${
          pkgs.writeText "options.md" (
            import ./lib/docs/options.nix {
              inherit lib;
              formaOptions = machine.lib.options;
              homeOptions = home.options;
            }
          )
        } "$out/reference/options.md"
        cp ${
          import ./lib/docs/cli.nix {
            inherit pkgs;
            inherit (machinePackages) forma;
          }
        } "$out/reference/cli.md"
        mkdir "$out/assets"
        PYTHONPATH=${./lib/cli/forma} ${adapterPython}/bin/python -B -c \
          'from forma.mascot import svg; print(svg(), end="")' > "$out/assets/mascot.svg"
        cp ${
          pkgs.writeText "packages.md" (
            import ./modules/packages/reference.nix {
              inherit lib;
              # The WinBoat inventory registers only while enabled.
              inherit
                (import ./lib/eval-configuration.nix {
                  inherit lib inputs;
                  modules = [
                    fixture
                    { programs.winboat.enable = true; }
                  ];
                })
                config
                ;
            }
          )
        } "$out/reference/packages.md"
      '';
      # The NixOS fixture machine, built through the same entry point.
      nixosMachine = mkFlake {
        modules = [
          ./checks/fixtures/nixos/configuration.nix
          ./checks/fixtures/nixos/generation-1.nix
        ];
        nixosModules = [ ./checks/fixtures/nixos/hardware.nix ];
      };
      extensionPurge = mkFlake {
        modules = [
          fixture
          { arch.extensions.fixture.purge = true; }
        ];
      };
      # The AI group of the fixture with `llama` in place of its own settings.
      aiGroup =
        llama:
        (mkFlake {
          modules = [
            fixture
            { programs.ai = { inherit llama; }; }
          ];
        }).packages.${system}.arch-switch.manifests.ai;
      sessionLock = import ./platforms/nixos/tests/session-lock.nix { inherit inputs pkgs; };
      # The checks, by the job that runs them: CI reads these groups.
      vmChecks = {
        runner-native = import ./modules/gitlab-runner/tests/native-vm.nix { inherit inputs; };
        sunshine-profiles = import ./modules/sunshine/tests {
          inherit pkgs;
          inherit (inputs) home-manager;
        };
        nixos-lifecycle = import ./platforms/nixos/tests/lifecycle.nix { inherit inputs pkgs; };
        nixos-desktop = import ./platforms/nixos/tests/desktop.nix { inherit inputs pkgs; };
        nixos-session-lock = sessionLock.start;
        nixos-session-keyring = sessionLock.keyring;
        nixos-session-cifra = sessionLock.cifra;
        nixos-session-recovery = sessionLock.recovery;
        nixos-session-idle = sessionLock.idle;
      };
      inherit
        (import ./modules/winboat/overlay.nix {
          inherit inputs;
          guestManifest = guestFixture.programs.winboat.guest.manifest;
        } pkgs pkgs)
        winboat
        ;
      packageChecks = {
        # Its build runs the FreeRDP, answer-file and podman-compose tests, and
        # checks where the fixture's guest provisioning payload lands.
        winboat-package = winboat;
        # Update Flake Lock judges a new release by this derivation, so a change
        # of the overlay that breaks only this one must fail here.
        winboat-patched-source = winboat.patchedSources;
        # The patched source with the recipe of nixpkgs, which no NixOS check
        # builds. Build Patched Packages runs the tests of the source.
        noctalia-package = (import ./modules/noctalia/overlay.nix { inherit inputs; } pkgs pkgs).noctalia;
      };
      otherChecks = {
        # The session bus is private, and nothing leaves the sandbox.
        gnome-keyring-clients = pythonTest "gnome-keyring-clients" {
          file = ./modules/keyring/tests/test_clients.py;
          packages = [
            pkgs.dbus
            pkgs.systemd
          ];
          inputs.daemon = "${
            (import ./modules/keyring/source.nix { inherit pkgs; }).package
          }/bin/gnome-keyring-daemon";
        };
        configuration = import ./checks/configuration.nix { inherit lib pkgs inputs; };
        capabilities = import ./checks/capabilities.nix {
          inherit
            lib
            pkgs
            inputs
            pythonTest
            ;
        };
        firewall-ruleset = import ./checks/firewall.nix { inherit lib pkgs inputs; };
        gvfs-module-parts = import ./checks/gvfs-module-parts.nix { inherit lib pkgs inputs; };
        # A fake FreeRDP client reads the launch pipe; no program of WinBoat is built.
        winboat-remoteapp-launch =
          pkgs.runCommand "winboat-remoteapp-launch" { nativeBuildInputs = [ pkgs.nodejs ]; }
            ''
              node ${./modules/winboat/tests/remoteapp-launch.js} ${winboat.patchedSources}/app
              touch "$out"
            '';
        inherit (import ./checks/source.nix { inherit lib pkgs; })
          source-format
          source-lint
          powershell-source
          source-gate
          ;
        # A committed file that differs from its generator is stale.
        docs-reference = pkgs.runCommand "docs-reference" { } ''
          if ! diff -ru ${./docs/reference} ${docs}/reference ||
            ! diff -u ${./docs/assets/mascot.svg} ${docs}/assets/mascot.svg; then
            echo "docs/reference or the mascot is stale; run just docs" >&2
            exit 1
          fi
          touch "$out"
        '';
        option-descriptions = import ./checks/option-descriptions.nix {
          inherit lib pkgs;
          formaOptions = machine.lib.options;
          homeOptions = home.options;
        };
        python-types = import ./checks/python-types.nix {
          inherit lib pkgs;
          inherit hostEngine;
        };
        arch-home = home.activationPackage;
        nixos-policy = import ./checks/nixos.nix { inherit lib pkgs inputs; };
        nixos-grub = import ./checks/nixos-grub.nix { inherit pkgs inputs; };
        nixos-system = nixosMachine.nixosConfigurations.nixfixture.config.system.build.toplevel;
        nixos-deployment = nixosMachine.packages.${system}.deployment;
      }
      // runnerFixture.checks
      // (import ./modules/gitlab-runner/tests/public-files.nix { inherit lib pkgs pythonTest; })
      // (import ./checks {
        inherit lib pkgs;
        inherit (machine.lib) deploymentName;
        archDeployment = machinePackages.deployment;
        packageManifest = pkgs.writeText "package-manifest.json" (
          builtins.toJSON machine.lib.packageManifest
        );
        homeGeneration = home.activationPackage;
        machineLib = machine.lib;
        inherit hostEngine pythonTest;
      })
      // (import ./platforms/arch/checks.nix {
        inherit
          pkgs
          adapterPython
          inputs
          pythonTest
          ;
        inherit (machinePackages)
          arch-switch
          llama-prepare
          hotspot-prepare
          ;
        aiChanged = aiGroup {
          hostCacheMiB = 173;
          proxy.httpsPort = 8443;
        };
        aiWithoutProxy = aiGroup { proxy.enable = false; };
        aiUndeclared = aiGroup { enable = false; };
        extensionPurgeSwitch = extensionPurge.packages.${system}.arch-switch;
        runnerManifest =
          runnerFixture.enabled.packages.${system}.arch-switch.manifests.gitlab-runner-frontend;
        etcPaths = machine.lib.configuration.arch;
      })
      // (import ./lib/home/checks.nix {
        inherit
          pkgs
          inputs
          adapterPython
          home
          pythonTest
          ;
      });
      checks = vmChecks // packageChecks // otherChecks;
      sourceTools = import ./checks/source-tools.nix { inherit lib pkgs; };
      sourceFiles = sourceTools.program {
        tools = [ pkgs.git ] ++ sourceTools.formatters ++ sourceTools.linters ++ sourceTools.powershell;
        env = sourceTools.linterEnv // sourceTools.powershellEnv;
      };
    in
    lib.recursiveUpdate machine {
      lib = {
        inherit mkFlake;
        # CI builds each group in its own job.
        checkGroups = builtins.mapAttrs (_: builtins.attrNames) {
          vm = vmChecks;
          package = packageChecks;
          other = otherChecks;
        };
        # The guest provisioning payload of the fixture; the Windows workflow runs it.
        guestProvisionFixture = import ./modules/winboat/guest-provision.nix {
          inherit pkgs;
          inherit (guestFixture.programs.winboat.guest) manifest;
        };
        # The patched and the upstream WinBoat guest server; the Windows workflow
        # installs both.
        guestServerFixture = import ./modules/winboat/tests/guest-server.nix { inherit inputs pkgs; };
        # The image sources, the test driver and its script, which scripts/arch_lock.py runs.
        archLock = import ./platforms/arch/tests/session-lock.nix {
          inherit lib pkgs machine;
          cifraMachine = (import ./lib/mk-flake.nix { inputs = fixtures.withCifra "fixture"; }) {
            modules = [
              fixture
              {
                services.cifra.enable = true;
                services.gnomeKeyring.enable = false;
              }
            ];
          };
        };
        # What scripts/container-test.sh deploys, built by one Nix process:
        # both generations, the account attributes and the SSH test key.
        container =
          let
            inherit (containerConfiguration.deployment) username;
            inherit
              (import ./modules/ai {
                inherit lib;
                config = containerConfiguration.ai.resolved;
              })
              artifacts
              ;
          in
          pkgs.linkFarm "forma-container-test" {
            deployment = container.packages.${system}.deployment;
            withdrawn = containerWithdrawn.packages.${system}.deployment;
            "attributes.json" = pkgs.writeText "forma-container-attributes.json" (
              builtins.toJSON {
                inherit username;
                inherit (containerConfiguration.users.users.${username}) homeDirectory;
                hostname = containerConfiguration.networking.hostname.name;
                # What the generated Codex profile must request.
                codex = {
                  inherit (artifacts.server) port;
                  model = artifacts.models.${artifacts.profiles.default.model}.id;
                };
              }
            );
            # nixpkgs' snakeoil test key, which the container configuration declares.
            id_ecdsa = (import "${inputs.nixpkgs}/nixos/tests/ssh-keys.nix" pkgs).snakeOilPrivateKey;
          };
      };

      packages.${system} = {
        inherit forma docs;
      };
      apps.${system} = {
        # `nix run github:abnertu/forma/<tag>#forma -- install` runs this app.
        forma = {
          type = "app";
          program = "${forma}/bin/forma";
          meta.description = "Install, plan, switch and inspect this machine";
        };
        just = {
          type = "app";
          program = "${pkgs.just}/bin/just";
          meta.description = "Run development recipes before Home Manager is active";
        };
      };

      devShells.${system}.default = pkgs.mkShell {
        packages = [
          (pkgs.python3.withPackages (pythonPackages: [
            pythonPackages.jinja2
            pythonPackages.rich
            hostEngine
          ]))
          pkgs.pyright
          pkgs.just
          pkgs.nix-output-monitor
          sourceFiles
        ]
        ++ sourceTools.formatters
        ++ sourceTools.linters;
      };

      checks.${system} = checks;

      # `nix fmt [path...]` formats the files of each language.
      formatter.${system} = pkgs.writeShellScriptBin "format" ''
        exec ${lib.getExe sourceFiles} format "$@"
      '';
    };
}
