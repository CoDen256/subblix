# ─────────────────────────────────────────────────────────────────────────────
#  EVERYTHING YOU ARE LIKELY TO CHANGE LIVES IN THIS FILE.
#  You should rarely need to open anything in modules/.
# ─────────────────────────────────────────────────────────────────────────────
{
  # --- Who you are -----------------------------------------------------------
  username = "coden";
  fullName = "Denys Chernyshov";

  # Your SSH public key. Get it with:  cat ~/.ssh/id_ed25519.pub
  # Without this you cannot log in after install. Replace the placeholder.
  sshPublicKey = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQC2ZH4uHNFP/yQWLQP24FdsM7SkSNKHGX5pIrwIydEx9sLNIKqOsZhAP0NmPvhGoWTNal6D6APUyjgYa0iVJeRpW7RWovOdDD6vuhKebWZpRLB5ALCE6lY57ROCyugyEvkPe5paQkMMoHkJXUJ5tyn3TWPP7Bj+G9J7xN49rquauSQXed0gMYdQFxBrt87CQN+b/b3Kr2e2rTltgMlzw1FZP5bcrL6vpR1P0KysRFrddw/CPOVKuN69EdyWJV4ETve5djPwpI1G0oIRfio+HjZtK+MuYeYjLmq8khRdRvnqg0ZgylVkC3ptRGlIXifa/vV8ehy0k48uwQ9Y3u7HvFlrkDDx56uRKCYqqG+onA2Dx+s3Yumf2VJR21wI4/Xu8xgG/BukiFuIrLTtdV8fUNsYIAmnqwN/5UsuP2YBo8FmMad5Y6K28n1NcVlgxSSyXkh5eWPPVWv8uVOzaETXyyeYfO9S0NITjPSoCh3Ymi8NFQ+dpqMlRdZDMESkOtKRrZFdHh104VGpTPmptgZYYUIXcDcJWOO2cOAKi5/wcJrx4M6mKmJ3GVinqI0ruAuACmEWwcpaQJEx9prdoTBtDg7T5yMDWWK0UCTZDsOpXxSVYnQf7gkbR90MZOi8yOj/sibBwtEB3I/Bfwn6TozF2wtW2w+2tnhrbuG63FHN0a8Klw== den.blackshov@gmail.com";

  # Optional: path on the SERVER holding a password hash for console login.
  # Leave null and set the password with `passwd` after install instead.
  # Never put the hash itself in this file -- the repo is public.
  userPasswordHashFile = null;

  # --- The machine -----------------------------------------------------------
  hostname = "media";
  timezone = "Europe/Berlin";
  locale = "en_GB.UTF-8";

  # The whole disk the server is installed on. THIS DISK GETS ERASED.
  # Find it from the installer with:  lsblk
  # Prefer a stable path, e.g. /dev/disk/by-id/ata-Samsung_SSD_...
  diskDevice = "/dev/sda";

  # --- Network ---------------------------------------------------------------
  # DHCP is the safe default: the server always gets an address.
  # For a fixed address you need BOTH useDHCP = false AND `interface` set below.
  # (A DHCP reservation on your router is often easier and works just as well.)
  useDHCP = true;
  staticIp = "192.168.1.50";
  prefixLength = 24;
  gateway = "192.168.1.1";
  nameservers = [ "192.168.1.1" "1.1.1.1" ];
  # REQUIRED for a static IP: the wired network device name.
  # Find it by running `ip link` on the server (e.g. "enp3s0", "eno1", "eth0").
  # If you leave this empty the static IP CANNOT be applied, and the server
  # falls back to DHCP so that it stays reachable -- look it up on your router.
  interface = "";

  # --- Media -----------------------------------------------------------------
  mediaRoot = "/srv/media";
  # Films and TV go in separate folders and become separate Jellyfin
  # libraries. TV needs its own library of type "tvshows", otherwise every
  # episode is catalogued as an individual film.
  moviesDir = "/srv/media/movies";
  showsDir = "/srv/media/shows";
  # Drop new files here. Radarr and Sonarr pick them up, rename them, and move
  # them into the folders above in the layout Jellyfin expects.
  inboxDir = "/srv/media/inbox";

  # Languages to KEEP when extracting subtitles out of film files. Anything
  # else embedded in the file is ignored -- some releases carry 20+ tracks.
  # List every alias a language can be tagged with: Norwegian appears as
  # nor/nob/nno and German as deu/ger depending on who made the file.
  subtitleLanguages = [ "nor" "nob" "nno" "deu" "ger" "eng" ];
  # Same languages in the 2-letter form the subtitle downloader wants.
  subtitleLanguagesShort = [ "no" "de" "en" ];

  # Install the Open Subtitles plugin, which adds a "Search subtitles" button
  # to each film so you can browse and pick a specific release by hand.
  # It needs an opensubtitles.com account; see INSTALL.md.
  installOpenSubtitlesPlugin = true;

  # Serve Jellyfin on plain http://<hostname>.local (port 80) via nginx, so
  # you don't have to type :8096. The direct port keeps working either way.
  enableHttpProxy = true;

  # --- Library organisation -------------------------------------------------
  # Radarr (films) and Sonarr (TV) rename and file things automatically;
  # Bazarr manages subtitles and needs those two to see your library.
  # NOTE: deliberately set up WITHOUT indexers or download clients -- they are
  # used here purely to organise files you put in the inbox yourself.
  enableArr = true;
  # How often to check the inbox for new files.
  inboxScanInterval = "*:0/5";

  # --- Telegram bot ----------------------------------------------------------
  # Send a film to your own bot and it lands in the inbox. Does nothing until
  # you run `telegram-setup` on the server; see INSTALL.md.
  enableTelegram = true;
  # Folders the bot may save to; the first is the default. With more than one,
  # you choose between them in the chat. All must be inside mediaRoot.
  telegramFolders = [ "/srv/media/inbox" ];
  # Refuse films that would leave less than this much free disk space.
  telegramMinFreeGB = 20;

  # --- Ports -----------------------------------------------------------------
  jellyfinPort = 8096;
  fileBrowserPort = 8080;
  radarrPort = 7878;
  sonarrPort = 8989;
  bazarrPort = 6767;

  # --- Self-update -----------------------------------------------------------
  # The server pulls this repo and rebuilds itself on a schedule.
  repoUrl = "github:coden256/subblix";
  autoUpgrade = true;
  autoUpgradeSchedule = "04:30";
  # Keep false: you don't want the server rebooting mid-film.
  autoUpgradeAllowReboot = false;

  # --- Housekeeping ----------------------------------------------------------
  # Delete system generations older than this (the disk is shared with movies).
  gcOlderThan = "14d";
  bootGenerationLimit = 10;
  # RAM set aside for transcoding scratch space, so the SSD isn't hammered.
  transcodeTmpfsSize = "4G";
}
