{
  inputs,
  # programs.winboat.guest.manifest; the default is an empty declaration.
  guestManifest ? {
    schemaVersion = 1;
    apps = [ ];
    registry = [ ];
  },
}:
final: _prev:
let
  pkgs = inputs.nixpkgs-unstable.legacyPackages.${final.stdenv.hostPlatform.system};
  inherit (pkgs) lib;
  electronArgument =
    file:
    lib.head (lib.filter (lib.hasPrefix "electron") (lib.attrNames (lib.functionArgs (import file))));
  # An unchanged copy of the recipe of nixpkgs, pinned so that a new WinBoat
  # waits for the patches of Forma and blocks no lock update. Update Flake Lock
  # copies a new release to a branch. Change the package here, never the copy.
  recipe = pkgs.callPackage ./recipe/package.nix {
    inherit freerdp;
    # The Electron that nixpkgs builds WinBoat with today, so that the copy
    # never holds one without support.
    ${electronArgument ./recipe/package.nix} =
      pkgs.${electronArgument "${inputs.nixpkgs-unstable}/pkgs/by-name/wi/winboat/package.nix"};
  };
  # nixpkgs can remove a maintainer whom the pinned copy still names.
  withoutMaintainers = meta: removeAttrs meta [ "maintainers" ];
  upstreamVersion = recipe.version;
  # WinBoat pushes its guest server to an existing guest when this version
  # changes, so the suffix follows the patch of that server. It keeps the old
  # project name: another suffix pushes the same server again. Change it together
  # with that patch, and in update-flake-lock.yml.
  serverPatch = builtins.substring 0 8 (builtins.hashFile "sha256" ./guest-server-clock.patch);
  version = "${upstreamVersion}-nacre.p${serverPatch}";
  freerdp = pkgs.freerdp.overrideAttrs (old: {
    # WinBoat has no USB passthrough with Podman, so cameras reach Windows
    # through the [MS-RDPECAM] channel. Its V4L backend needs libv4l.
    buildInputs = old.buildInputs ++ [ pkgs.libv4l ];
    cmakeFlags = old.cmakeFlags ++ [ "-DCHANNEL_RDPECAM_CLIENT:BOOL=ON" ];
    patches = (old.patches or [ ]) ++ [
      ./freerdp-unfocused-remoteapp-move.patch
      ./freerdp-remoteapp-x11-ime.patch
      ./freerdp-remoteapp-style-before-map.patch
    ];
    postPatch = (old.postPatch or "") + ''
      cp ${./tests/remoteapp-move.c} client/X11/TestFormaRemoteAppMove.c
      cp ${./tests/remoteapp-ime.c} client/X11/TestFormaRemoteAppIme.c
      cp ${./tests/remoteapp-style.c} client/X11/TestFormaRemoteAppStyle.c
      cat >> client/X11/CMakeLists.txt <<'EOF'
      add_executable(TestFormaRemoteAppMove EXCLUDE_FROM_ALL TestFormaRemoteAppMove.c)
      target_link_libraries(TestFormaRemoteAppMove PRIVATE xfreerdp-client)
      add_executable(TestFormaRemoteAppStyle EXCLUDE_FROM_ALL TestFormaRemoteAppStyle.c)
      target_link_libraries(TestFormaRemoteAppStyle PRIVATE xfreerdp-client)
      add_executable(TestFormaRemoteAppIme EXCLUDE_FROM_ALL TestFormaRemoteAppIme.c)
      target_link_libraries(TestFormaRemoteAppIme PRIVATE xfreerdp-client)
      # Xlib frees a context when its input method exits, so a stale context
      # shows as a double free in this process's allocator.
      target_compile_options(TestFormaRemoteAppIme PRIVATE -fsanitize=address)
      target_link_options(TestFormaRemoteAppIme PRIVATE -fsanitize=address)
      EOF
    '';
    doCheck = true;
    nativeCheckInputs = (old.nativeCheckInputs or [ ]) ++ [
      (pkgs.qt6Packages.fcitx5-with-addons.override { addons = [ pkgs.fcitx5-chewing ]; })
      pkgs.dbus
      pkgs.xdotool
      pkgs.xvfb-run
    ];
    checkPhase = ''
      runHook preCheck
      cmake --build . --target TestFormaRemoteAppMove TestFormaRemoteAppStyle TestFormaRemoteAppIme
      # A hung X or input method test fails here with its output, instead of
      # holding the build until the CI job times out without a log.
      limit() { timeout --kill-after=10 300 "$@"; }
      limit xvfb-run -a -s '-screen 0 1280x800x24 -nolisten tcp' ./client/X11/TestFormaRemoteAppMove
      limit xvfb-run -a -s '-screen 0 1280x800x24 -nolisten tcp' ./client/X11/TestFormaRemoteAppStyle
      for scenario in compose absent restart unwatched; do
        limit bash ${./tests/remoteapp-ime.sh} ./client/X11/TestFormaRemoteAppIme "$scenario"
      done
      runHook postCheck
    '';
  });
  podmanCompose = pkgs.podman-compose.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [
      ./podman-credentials.patch
      ./podman-usb.patch
    ];
  });
  # The Windows image in the Podman template of WinBoat; sourceEdits compares it.
  dockurVersion = "6.05";
  dockurSource = pkgs.fetchFromGitHub {
    owner = "dockur";
    repo = "windows";
    tag = "v${dockurVersion}";
    hash = "sha256-IyqDVXPQZzJpG865YLtqNbTFaDzNY+IXq/pIoo2R34c=";
  };
  cldrWindowsZones = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/unicode-org/cldr/release-48/common/supplemental/windowsZones.xml";
    hash = "sha256-nPPbajH7OC/uIbcL5v66HoJ2aw/NBuYmH7eTanPlN/8=";
  };
  windowsTimeZones =
    pkgs.runCommand "winboat-windows-time-zones.json" { nativeBuildInputs = [ pkgs.python3 ]; }
      ''
        python3 ${./windows-time-zones.py} ${cldrWindowsZones} ${pkgs.tzdata}/share/zoneinfo/tzdata.zi "$out"
      '';
  # The Compose file of a guest that exists sets the variables of the old project
  # name, so the patches and the test of the script keep them.
  dockurAnswer =
    pkgs.runCommand "winboat-dockur-answer.sh"
      {
        nativeBuildInputs = [
          pkgs.iconv
          pkgs.libxml2
          pkgs.patch
          pkgs.python3
          pkgs.xmlstarlet
        ];
      }
      ''
        cp ${dockurSource}/src/answer.sh answer.sh
        chmod u+w answer.sh
        patch -p1 < ${./dockur-credentials.patch}
        patch -p1 < ${./dockur-time-zone.patch}
        cp answer.sh answer-reference.sh
        patch -p1 < ${./dockur-utc-clock.patch}
        bash -n answer.sh
        python3 ${./tests/guest-time-zone.py} answer.sh ${windowsTimeZones}
        python3 ${./tests/guest-utc-clock.py} answer.sh answer-reference.sh ${dockurSource}/assets
        install -m 0555 answer.sh "$out"
      '';
  # A container keeps this path from its creation on, so it is a link in the home
  # (home.nix) and not a store path. Podman follows the link at each start. Another
  # path here breaks every container that exists.
  dockurAnswerTarget = ".local/share/nix-config/winboat/answer.sh";
  guestProvision = import ./guest-provision.nix {
    inherit pkgs;
    manifest = guestManifest;
  };
  # The edits after the patches. The arguments are the store paths in the text.
  sourceEdits =
    {
      freerdp,
      podmanCompose,
      windowsTimeZones,
    }:
    ''
      # The answer file of another version can break a new guest installation.
      grep -q -F '"ghcr.io/dockur/windows:${dockurVersion}"' src/renderer/data/podman.ts || {
        image=$(grep -o 'ghcr.io/dockur/windows:[^"]*' src/renderer/data/podman.ts || true)
        echo "WinBoat uses the Windows image ''${image:-of another name}, but modules/winboat/overlay.nix pins Dockur ${dockurVersion}" >&2
        exit 1
      }
      # The patch comes from stdin, so patch does not name it in the log.
      echo "applying patch guest-provision.patch"
      patch ${toString patchFlags} < ${./guest-provision.patch}
      substituteInPlace package.json \
        --replace-fail '"version": "${upstreamVersion}"' '"version": "${version}"'
      substituteInPlace src/renderer/utils/getFreeRDP.ts \
        --replace-fail 'new FreeRDPInstallation("xfreerdp3")' 'new FreeRDPInstallation("${freerdp}")'
      substituteInPlace src/renderer/lib/winboat.ts \
        --replace-fail '"/microphone:sys:pulse",' '"/microphone:sys:pulse", "/dvc:rdpecam",'
      substituteInPlace src/renderer/lib/containers/podman.ts \
        --replace-fail '"podman-compose"' '"${podmanCompose}"'
      substituteInPlace src/renderer/data/podman.ts \
        --replace-fail '@formaDockurAnswer@' "\''${HOME}/${dockurAnswerTarget}" \
        --replace-fail '@formaWindowsTimeZones@' '${windowsTimeZones}'
    '';
  editPaths = {
    freerdp = "${freerdp}/bin/xfreerdp";
    podmanCompose = lib.getExe podmanCompose;
    windowsTimeZones = "${windowsTimeZones}";
  };
  # The recipe with the version of Forma, before the patches.
  versioned = recipe.overrideAttrs {
    # WinBoat pushes the guest server payload when its version differs from the
    # app's package.json version, so the suffix reaches the existing guest once.
    inherit version;
    # The recipe derives the source tag from `version`.
    inherit (recipe) src;
  };
  patchSource =
    name: package: patches: edits:
    pkgs.applyPatches {
      inherit name;
      inherit (package) src;
      prePatch = package.prePatch or "";
      inherit patchFlags;
      patches = (package.patches or [ ]) ++ patches;
      postPatch = (package.postPatch or "") + edits;
    };
  # With fuzz, a changed source can take a hunk at a wrong place and still build.
  patchFlags = [
    "-p1"
    "-F0"
  ];
  # `patches` of the app does not reach the separate Go build of the server.
  serverPatches = [ ./guest-server-clock.patch ];
  appPatches = [
    ./guest-credentials.patch
    ./enable-remoteapp-xim.patch
    ./guest-start.patch
    ./guest-time-zone.patch
  ];
  # The same text without a dependency on the programs that it names.
  sourceEditsAlone =
    let
      edits = sourceEdits (lib.mapAttrs (_: builtins.unsafeDiscardStringContext) editPaths);
    in
    assert lib.assertMsg (
      lib.attrNames (builtins.getContext edits) == [ "${./guest-provision.patch}" ]
    ) "The patched source of WinBoat would build more than the source";
    edits;
  # The source with every patch and edit. Update Flake Lock tries a new release
  # with it, in a job that must build no program.
  patchedSources = pkgs.linkFarm "winboat-patched-sources" {
    app = patchSource "winboat-app-source" versioned appPatches sourceEditsAlone;
    server = patchSource "winboat-server-source" versioned.guest-server serverPatches "";
  };
in
{
  winboat = versioned.overrideAttrs (old: {
    passthru = old.passthru // {
      inherit patchedSources dockurAnswerTarget;
      upstream = recipe;
    };
    meta = withoutMaintainers old.meta;
    guest-server = old.guest-server.overrideAttrs (server: {
      inherit patchFlags;
      patches = (server.patches or [ ]) ++ serverPatches;
      meta = withoutMaintainers server.meta;
    });
    inherit patchFlags;
    patches = (old.patches or [ ]) ++ appPatches;
    postPatch = (old.postPatch or "") + sourceEdits editPaths;
    # WinBoat copies guest_server to the guest's C:\OEM at each installation.
    # installPhase has made the update archive, so no existing guest gets
    # the payload.
    postInstall = (old.postInstall or "") + ''
      cp -r ${guestProvision} $out/share/winboat/resources/guest_server/nix-config
      ln -s ${dockurAnswer} $out/share/winboat/dockur-answer.sh
    '';
    doInstallCheck = true;
    nativeInstallCheckInputs = (old.nativeInstallCheckInputs or [ ]) ++ [ pkgs.unzip ];
    installCheckPhase = ''
      runHook preInstallCheck
      server=$out/share/winboat/resources/guest_server
      # A missing or unreadable archive fails here, not in a pipeline.
      entries=$(unzip -Z1 "$server/winboat_guest_server.zip")
      if grep '^nix-config' <<<"$entries"; then
        echo "winboat_guest_server.zip holds the guest provisioning payload" >&2
        exit 1
      fi
      runHook postInstallCheck
    '';
  });
}
