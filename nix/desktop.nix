# nix/desktop.nix — Hermes Desktop (Electron) app build + wrapper
#
# `hermesAgent` is the fully-built `.#default` package — it ships the
# `hermes` binary with the venv, runtime PATH, bundled skills/plugins, etc.
# already wired up.  We point the desktop at it via the existing
# `HERMES_DESKTOP_HERMES` override env var, so the desktop's resolver
# uses our fully wrapped binary before the mutable managed install.
# No reimplementation of the agent resolution in this wrapper.
{
  pkgs,
  lib,
  stdenv,
  makeWrapper,
  hermesNpmLib,
  electron,
  hermesAgent,
  installStampFile,
  generatedIcons,
  python3,
  # Environment to bake into the launcher. A GUI launcher reads none of the
  # shell profile, so a variable that an interactive shell exports does not
  # reach an app that the desktop menu starts. The Home Manager module passes
  # HERMES_HOME and HERMES_MANAGED here, which gives the app the same state
  # directory as the services.
  extraEnv ? { },
  # Shell lines to run before the app starts. A secret belongs here and never
  # in extraEnv: makeWrapper writes a --set value into the Nix store, which
  # all users can read. A --run line reads the value from a runtime path at
  # each start instead.
  extraRun ? [ ],
  ...
}:
let
  wrapperEnv = {
    # set HERMES_DESKTOP_HERMES to the absolute path of the nix-built `hermes`
    # binary so the deployment override selects our fully wrapped hermes install.
    HERMES_DESKTOP_HERMES = lib.getExe hermesAgent;
    ELECTRON_IS_DEV = "0";
  }
  # extraEnv overrides the defaults
  // extraEnv;

  wrapperArgs = [
    "--add-flags"
    "--enable-features=WaylandWindowDecorations"
    "--add-flags"
    "${placeholder "out"}/share/hermes-desktop"
  ]
  ++ lib.concatLists (
    lib.mapAttrsToList (name: value: [
      "--set"
      name
      (toString value)
    ]) wrapperEnv
  )
  ++ lib.concatMap (line: [
    "--run"
    line
  ]) extraRun;

  # node-pty ships no Electron-tagged prebuild we can trust to match this
  # exact nixpkgs electron version, so it's always compiled from source
  # against Electron's own headers (not whatever Node ran `pnpm`).
  targetPlatform =
    if stdenv.hostPlatform.isDarwin then
      "darwin"
    else if stdenv.hostPlatform.isLinux then
      "linux"
    else
      throw "hermes-desktop: unsupported host platform for node-pty staging";

  targetArch =
    if stdenv.hostPlatform.isAarch64 then
      "arm64"
    else if stdenv.hostPlatform.isx86_64 then
      "x64"
    else
      throw "hermes-desktop: unsupported host arch for node-pty staging";

  # Build the renderer (dist/ + electron/ + package.json).
  renderer = hermesNpmLib.buildPnpmPackage {
    dirs = [
      "apps/desktop"
      "apps/shared"
      # get-windows (desktop optionalDependency) and tests-js declare the SAME
      # peer-suffixed lockfile variant; a filtered install that omits the
      # tests-js importer cannot link it and the desktop build fails on the
      # missing macOS helper. Co-select it so the variant resolves.
      "tests-js"
      "pm/lock.json"
      "scripts/build/desktop.mjs"
      "scripts/build/freshness.mjs"
      "scripts/build/frontend-common.mjs"
      # product-identity.cjs resolves the channel request through the
      # packaging helper (and its content-types table).
      "scripts/msix-shared.mjs"
      "scripts/release-content-types.json"
      # apps/desktop/vite.config.ts imports regionHash from here (the approvalCard build-time slot).
      "ui-tui/src/sdk/ext/slotRegion.mjs"
    ];
    pname = "hermes-desktop-renderer";

    # The default filter covers the first dir and its workspace deps; get-windows'
    # shared variant additionally needs the tests-js importer selected (see dirs).
    pnpmWorkspaces = [
      "{./apps/desktop}..."
      "{./apps/shared}..."
      "{./tests-js}..."
    ];

    # node-gyp's build interpreter.
    nativeBuildInputs = [ python3 ];

    doCheck = true;

    buildPhase = ''
      runHook preBuild

      patchShebangs .

      # The native provider runs before compilation. Compile node-pty against
      # the exact Electron runtime this derivation ships (the nixpkgs
      # `electron`). Its headers come from nixpkgs' own `electron.headers`
      # derivation — version-locked to `electron`, so it tracks every bump
      # automatically with no hand-pinned hash to go stale, needs no network
      # (node-gyp's --disturl path can't run in the sandbox), and is already
      # the --nodedir layout. Same pattern as signal-desktop / github-desktop /
      # session-desktop / rstudio in nixpkgs.
      ${lib.getExe hermesNpmLib.node-gyp} rebuild \
        --directory=apps/desktop/node_modules/node-pty \
        --build-from-source \
        --runtime=electron \
        --target=${electron.version} \
        --arch=${targetArch} \
        --nodedir=${electron.headers} \
        --disturl="" \
        --offline

      node apps/desktop/scripts/stage-native-deps.mjs \
        --source "$PWD" --out "$TMPDIR/desktop-native-deps" \
        --platform ${targetPlatform} --arch ${targetArch}
      node scripts/build/desktop.mjs \
        --source "$PWD" --out "$PWD/apps/desktop/dist" \
        --icons ${generatedIcons} --stamp ${installStampFile} \
        --native-deps "$TMPDIR/desktop-native-deps" \
        --platform ${targetPlatform} --typecheck

      runHook postBuild
    '';

    checkPhase = ''
      runHook preCheck

      pushd apps/desktop

        node scripts/assert-dist-built.mjs

        # validate staged node-pty native binary is present.
        STAGED_PTY_NODE="./dist/node_modules/node-pty/build/Release/pty.node"

        if [ ! -f "$STAGED_PTY_NODE" ]; then
          echo "FATAL: Missing staged node-pty native binary at $STAGED_PTY_NODE"
          echo "node-pty must be compiled natively"
          exit 1
        fi
        
      popd

      runHook postCheck
    '';

    installPhase = ''
      runHook preInstall
      mkdir -p $out
      # The shared product contains renderer, main/preload, and native deps.
      cp -rn apps/desktop/dist $out/

      cp ${installStampFile} $out/install-stamp.json

      cp -n apps/desktop/package.json $out/
      runHook postInstall
    '';
  };
in

# Electron wrapper: nixpkgs' electron binary pointed at the renderer dir.
stdenv.mkDerivation {
  pname = "hermes-desktop";
  inherit (renderer) version;

  dontUnpack = true;
  dontBuild = true;

  nativeBuildInputs = [
    makeWrapper
    python3
  ];

  installPhase = ''
    runHook preInstall

    mkdir -p $out/share/hermes-desktop $out/bin
    cp -r ${renderer}/* $out/share/hermes-desktop/

    # Standard nixpkgs pattern for electron-builder apps: patch process.resourcesPath
    # to point to the app's directory. In Nix, unpackaged electron defaults this
    # to the electron distribution's resources path, breaking extraResources lookups.
    # esbuild code-splitting moves main-process code out of the electron-main.mjs
    # entry stub into dist/electron-chunk-*.mjs, so patch every matching bundle and
    # fail closed if none contain it.
    patched=0
    for f in "$out"/share/hermes-desktop/dist/electron-*.mjs; do
      if [ -f "$f" ] && grep -Fq "process.resourcesPath" "$f"; then
        substituteInPlace "$f" \
          --replace-fail "process.resourcesPath" "'$out/share/hermes-desktop'"
        patched=$((patched + 1))
      fi
    done
    if [ "$patched" -eq 0 ]; then
      echo "ERROR: process.resourcesPath not found in any $out/share/hermes-desktop/dist/electron-*.mjs file" >&2
      exit 1
    fi

    # Wrap the nixpkgs electron binary to launch our app.
    makeWrapper ${lib.getExe electron} $out/bin/hermes-desktop \
      ${lib.escapeShellArgs wrapperArgs}

    ${lib.optionalString stdenv.hostPlatform.isDarwin ''
      # macOS: a bare binary is no app for Spotlight, Launchpad or the Dock. Copy nixpkgs'
      # Electron.app, give it Hermes' identity and icon, and launch through the same env and
      # renderer as bin/hermes-desktop. Electron's helper processes keep their upstream names.
      app=$out/Applications/Hermes.app
      mkdir -p $out/Applications
      cp -a ${electron}/Applications/Electron.app $app
      chmod -R u+w $app
      cp ${generatedIcons}/apps/desktop/assets/icon.icns $app/Contents/Resources/icon.icns
      cat > $app/Contents/Info.plist <<'PLIST'
      <?xml version="1.0" encoding="UTF-8"?>
      <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
      <plist version="1.0">
      <dict>
        <key>CFBundleDevelopmentRegion</key><string>en</string>
        <key>CFBundleDisplayName</key><string>Hermes</string>
        <key>CFBundleExecutable</key><string>Hermes</string>
        <key>CFBundleIconFile</key><string>icon.icns</string>
        <key>CFBundleIdentifier</key><string>com.nousresearch.hermes</string>
        <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
        <key>CFBundleName</key><string>Hermes</string>
        <key>CFBundlePackageType</key><string>APPL</string>
        <key>CFBundleShortVersionString</key><string>${renderer.version}</string>
        <key>CFBundleVersion</key><string>${renderer.version}</string>
        <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
        <key>LSMinimumSystemVersion</key><string>12.0</string>
        <key>NSHighResolutionCapable</key><true/>
        <key>NSMicrophoneUsageDescription</key><string>Hermes uses the microphone for voice input.</string>
        <key>NSAppTransportSecurity</key><dict><key>NSAllowsArbitraryLoads</key><true/></dict>
      </dict>
      </plist>
      PLIST
      cat > $app/Contents/MacOS/Hermes <<'LAUNCHER'
      #!/bin/sh
      ${lib.concatStringsSep "\n" (lib.mapAttrsToList (name: value: "export ${name}=${lib.escapeShellArg (toString value)}") wrapperEnv)}
      ${lib.concatStringsSep "\n" extraRun}
      exec "$(dirname "$0")/Electron" --enable-features=WaylandWindowDecorations "${placeholder "out"}/share/hermes-desktop" "$@"
      LAUNCHER
      chmod +x $app/Contents/MacOS/Hermes
    ''}

    # XDG launcher entry
    mkdir -p $out/share/applications $out/share/icons/hicolor/1024x1024/apps
    install -m 0644 ${generatedIcons}/apps/desktop/assets/icon.png \
      $out/share/icons/hicolor/1024x1024/apps/hermes.png
    export PYTHONPATH=$(mktemp -d)
    cp ${../hermes_cli/linux_desktop_entry.py} "$PYTHONPATH/linux_desktop_entry.py"
    export DESKTOP_EXEC="$out/bin/hermes-desktop"
    export DESKTOP_ICON="$out/share/icons/hicolor/1024x1024/apps/hermes.png"
    entry_name=$(python3 -c 'from linux_desktop_entry import DESKTOP_ENTRY_NAME; print(DESKTOP_ENTRY_NAME)')
    python3 -c 'import os; from linux_desktop_entry import render_desktop_entry; print(render_desktop_entry(os.environ["DESKTOP_EXEC"], os.environ["DESKTOP_ICON"]))' > "$out/share/applications/$entry_name"
    runHook postInstall
  '';

  # Sign last: fixupPhase rewrites the launcher's shebang and Mach-O load commands, and a
  # signature made in installPhase no longer matches the bundle.
  postFixup = lib.optionalString stdenv.hostPlatform.isDarwin ''
    /usr/bin/codesign --force --sign - $out/Applications/Hermes.app
  '';

  passthru = {
    inherit (renderer.passthru) packageJsonPath;
  };

  meta = with lib; {
    description = "Native Electron desktop shell for Hermes Agent";
    homepage = "https://github.com/NousResearch/hermes-agent";
    license = licenses.mit;
    platforms = platforms.unix;
    mainProgram = "hermes-desktop";
  };
}
