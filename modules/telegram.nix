{ pkgs, lib, settings, ... }:
let
  stateDir = "/var/lib/telegram-ingest";
  # Hidden, so the subtitle jobs skip it.
  stagingDir = "${settings.mediaRoot}/.telegram-incoming";
  configFile = "/var/lib/secrets/telegram.json";
  sortTrigger = "${stateDir}/sort-now";

  folders = settings.telegramFolders;
  usesInbox = lib.elem settings.inboxDir folders;

  # Checked with flake8 at build time, like shellcheck for the shell scripts.
  mkPython = name: pkgs.writers.writePython3Bin name {
    libraries = with pkgs.python3Packages; [ telethon cryptg ];
    flakeIgnore = [ "E501" "W503" ];
  } (builtins.readFile (../scripts + "/${name}.py"));

  ingest = mkPython "telegram-ingest";
  setup = mkPython "telegram-setup";
  # `telegram-bot`: logs, status, start and stop.
  control = pkgs.writeShellApplication {
    name = "telegram-bot";
    runtimeInputs = with pkgs; [ systemd coreutils ];
    text = builtins.readFile ../scripts/telegram-bot.sh;
  };
in
lib.mkIf settings.enableTelegram {
  # A Telegram bot that saves the videos you send it into the inbox.
  #
  # Does nothing until you run `telegram-setup` on the server, which asks for
  # the credentials and links your account. See INSTALL.md.

  assertions = [
    {
      assertion = folders != [ ]
        && lib.all (f: lib.hasPrefix "${settings.mediaRoot}/" f && !lib.hasInfix ".." f) folders;
      message = "telegramFolders in settings.nix must list at least one folder, all inside mediaRoot.";
    }
    {
      assertion = usesInbox -> settings.enableArr;
      message = "telegramFolders contains the inbox, but nothing sorts it while enableArr is false.";
    }
  ];

  users.users.telegram-ingest = {
    isSystemUser = true;
    group = "media";
  };

  systemd.tmpfiles.rules =
    [ "d ${stagingDir} 0770 telegram-ingest media - -" ]
    # The usual folders are created by their own modules.
    ++ map (f: "d ${f} 0775 ${settings.username} media - -")
      (lib.subtractLists [ settings.inboxDir settings.moviesDir settings.showsDir ] folders);

  environment.systemPackages = [ setup control ];

  systemd.services.telegram-ingest = {
    description = "Save videos sent to the Telegram bot";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    wantedBy = [ "multi-user.target" ];

    # Not set up yet is a normal state, not a failure.
    unitConfig.ConditionPathExists = configFile;
    # Keep trying through long internet outages.
    startLimitIntervalSec = 0;

    environment = {
      FOLDERS = builtins.toJSON folders;
      STAGING_DIR = stagingDir;
      MIN_FREE_GB = toString settings.telegramMinFreeGB;
      INBOX = settings.inboxDir;
      SORT_TRIGGER = sortTrigger;
    };

    serviceConfig = {
      ExecStart = "${ingest}/bin/telegram-ingest";
      User = "telegram-ingest";
      Group = "media";
      UMask = "0002";                # Radarr and Sonarr must be able to move the files
      LoadCredential = "telegram.json:${configFile}";
      StateDirectory = "telegram-ingest";
      StateDirectoryMode = "0700";   # holds the bot's login session
      Restart = "always";
      RestartSec = 10;
      RestartPreventExitStatus = 78; # credentials rejected; retrying won't help
      Nice = 10;

      # Writable as ONE path on purpose. Listing the staging folder and the
      # inbox separately would make each its own mount, and a file can't be
      # moved atomically between mounts even on the same disk.
      ProtectSystem = "strict";
      ReadWritePaths = [ settings.mediaRoot ];
      # The finished library stays off limits unless you listed it.
      ReadOnlyPaths = map (d: "-${d}")
        (lib.subtractLists folders [ settings.moviesDir settings.showsDir ]);
      ProtectHome = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectKernelTunables = true;
      ProtectKernelModules = true;
      ProtectControlGroups = true;
      NoNewPrivileges = true;
      CapabilityBoundingSet = "";
      RestrictSUIDSGID = true;
      RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
      LockPersonality = true;
    };
  };

  # The bot isn't allowed to start services. It touches a file instead, and
  # this runs the sorter right away rather than at the next timer tick.
  systemd.paths.telegram-sort = lib.mkIf usesInbox {
    description = "Sort the inbox as soon as a Telegram download finishes";
    wantedBy = [ "multi-user.target" ];
    pathConfig = {
      PathModified = sortTrigger;
      Unit = "inbox-import.service";
    };
  };
}
