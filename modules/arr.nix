{ pkgs, lib, settings, ... }:
let
  arrEnv = {
    MOVIES_DIR = settings.moviesDir;
    SHOWS_DIR = settings.showsDir;
    INBOX = settings.inboxDir;
    # Must include the urlbase set below, or every API call 404s.
    RADARR_URL = "http://127.0.0.1:${toString settings.radarrPort}/radarr";
    SONARR_URL = "http://127.0.0.1:${toString settings.sonarrPort}/sonarr";
    # Follow the module's dataDir rather than relying on the scripts' guesses,
    # so changing dataDir can't silently break provisioning. Note nixpkgs uses
    # the legacy "NzbDrone" directory name even for Sonarr v4.
    RADARR_CONFIG = "/var/lib/radarr/.config/Radarr/config.xml";
    SONARR_CONFIG = "/var/lib/sonarr/.config/NzbDrone/config.xml";
  };
  mkScript = name: pkgs.writeShellApplication {
    inherit name;
    runtimeInputs = with pkgs; [ curl jq coreutils gnugrep gnused ];
    text = builtins.readFile (../scripts + "/${name}.sh");
  };
  provisionArr = mkScript "provision-arr";
  inboxImport = mkScript "inbox-import";
  arrKeys = mkScript "arr-keys";
in
lib.mkIf settings.enableArr {
  # Radarr (films), Sonarr (TV) and Bazarr (subtitles).
  #
  # Set up for ORGANISATION ONLY: no indexers, no download clients, no
  # automatic searching. You put a file in the inbox, they recognise it,
  # rename it and move it into the library in the layout Jellyfin wants.
  #
  # All three run as members of the `media` group with a group-writable umask,
  # so files they create stay readable by Jellyfin and the subtitle timers.

  services.radarr = {
    enable = true;
    group = "media";
    openFirewall = false;              # ports opened together in network.nix
    settings.server.port = settings.radarrPort;
    settings.server.urlbase = "/radarr";
  };

  services.sonarr = {
    enable = true;
    group = "media";
    openFirewall = false;
    settings.server.port = settings.sonarrPort;
    settings.server.urlbase = "/sonarr";
  };

  services.bazarr = {
    enable = true;
    group = "media";
    openFirewall = false;
    listenPort = settings.bazarrPort;
  };

  # Without this, imported files are created 0644/0755 owned by radarr:media
  # and the subtitle timers (which run as root:media with umask 0002) can't
  # write sidecars next to them.
  systemd.services.radarr.serviceConfig.UMask = lib.mkForce "0002";
  systemd.services.sonarr.serviceConfig.UMask = lib.mkForce "0002";
  systemd.services.bazarr.serviceConfig.UMask = lib.mkForce "0002";

  systemd.tmpfiles.rules = [
    "d ${settings.inboxDir} 0775 ${settings.username} media - -"
  ];

  # `arr-keys` prints the API keys you need when connecting Bazarr.
  environment.systemPackages = [ arrKeys ];

  # The shared helper the scripts source at runtime.
  environment.etc."subblix/arr-lib.sh".source = ../scripts/arr-lib.sh;

  networking.firewall.allowedTCPPorts = [
    settings.radarrPort
    settings.sonarrPort
    settings.bazarrPort
  ];

  # --- configure Radarr/Sonarr for organise-only use ------------------------
  systemd.services.arr-provision = {
    description = "Configure Radarr and Sonarr (root folders, renaming)";
    after = [ "radarr.service" "sonarr.service" ];
    wants = [ "radarr.service" "sonarr.service" ];
    wantedBy = [ "multi-user.target" ];
    environment = arrEnv;
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${provisionArr}/bin/provision-arr";
      # Reads each service's config.xml for its API key.
      User = "root";
    };
  };

  # --- sort the inbox -------------------------------------------------------
  systemd.services.inbox-import = {
    description = "Sort new files from the inbox into the library";
    after = [ "radarr.service" "sonarr.service" ];
    environment = arrEnv;
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${inboxImport}/bin/inbox-import";
      User = "root";
      Group = "media";
      UMask = "0002";
      Nice = 10;
    };
  };
  systemd.timers.inbox-import = {
    description = "Periodically sort the inbox";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = settings.inboxScanInterval;
      Persistent = true;
      RandomizedDelaySec = "30s";
      Unit = "inbox-import.service";
    };
  };
}
