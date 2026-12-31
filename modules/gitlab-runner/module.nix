# Runner owns native instance state; this module owns only its Arch wiring.
{
  config,
  lib,
  pkgs,
  inputs,
  ...
}:
let
  cfg = config.services.gitlabRunner;
  public = import ./interface.nix {
    inherit lib;
    inherit (cfg) configFiles;
  };
  instances = map (file: lib.removeSuffix ".toml" (baseNameOf (toString file))) cfg.configFiles;
in
{
  options.services.gitlabRunner = {
    enable = lib.mkEnableOption "deployment of the declared GitLab Runner instances";
    configFiles = lib.mkOption {
      type = lib.types.listOf lib.types.path;
      default = [ ];
      description = ''
        Public instance TOML files, named after their instances.
        [GitLab Runner](../gitlab-runner.md) gives their rules.
      '';
    };
    package = lib.mkOption {
      type = lib.types.package;
      readOnly = true;
      internal = true;
      description = "The runnerctl controller configured with the declared files.";
    };
  };

  config.services.gitlabRunner.package = import ./configured-controller.nix {
    inherit lib pkgs;
    inherit (public) root configFiles;
    controller = inputs.gitlab-runner.packages.${pkgs.stdenv.hostPlatform.system}.runnerctl;
  };

  # Package inventory of logical names. modules/packages/catalog.nix maps them
  # and tells you how to change them. `required` lists the packages that a Forma
  # unit, session, alias or configuration file starts or loads.
  # Shared container packages remain with virtualization.
  config.packageInventory.gitlab-runner = {
    inherit (cfg) enable;
    required = [ "slirp4netns" ];
  };
  config.arch = lib.mkIf cfg.enable {
    # One extension for each instance, so core purges an instance that the
    # declaration no longer names. The names come from the file names alone:
    # an invalid file must not hide the assertions of the configuration.
    extensions = lib.listToAttrs (
      map (name: {
        name = "gitlab-runner-${name}";
        value = {
          label = "GitLab Runner ${name}";
          adapter = ./adapter.py;
          manifest = {
            executable = "${cfg.package}/bin/runnerctl";
            instances = [ name ];
          };
          purge = true;
        };
      }) instances
    );
  };
}
