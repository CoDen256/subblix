# Setting up the media server

Follow this top to bottom. Every command is labelled with where to run it:

- **[laptop]** — the computer you're using now
- **[server]** — the headless box, via the USB installer or later over SSH

Roughly 20 minutes of your time, plus up to half an hour of waiting while it builds.

---

## What you need

- The headless PC, connected to your router **with a network cable**
- Your NixOS installer USB stick
- **A monitor and keyboard on the server for Steps 4–6.** You can unplug them
  afterwards and never attach them again — but you do need them for the
  install itself. There is no way to install a headless machine blind.
- The server's disk will be **completely erased**

---

## Step 1 — Get your SSH key [laptop]

This is how you'll log in afterwards.

```bash
cat ~/.ssh/id_ed25519.pub
```

If that prints a line starting with `ssh-ed25519` or `ssh-rsa`, copy it.
If it says "No such file", create one first:

```bash
ssh-keygen -t ed25519 -C "you@yourmachine"   # press Enter at every prompt
cat ~/.ssh/id_ed25519.pub
```

---

## Step 2 — First pass at settings [laptop]

Open `settings.nix`. It's the only file you need to touch. Set these now:

| Setting | What to put |
|---|---|
| `sshPublicKey` | The line you just copied |
| `username` | Your login name on the server |
| `fullName` | Your name (cosmetic) |
| `timezone` | e.g. `Europe/Berlin` |
| `repoUrl` | Your repo, e.g. `github:yourname/subblix` |

**Leave the network settings alone for now.** They default to DHCP, which
always works. You can switch to a fixed address in Step 9, once the server can
tell you what its network card is called.

You'll come back and set `diskDevice` in Step 4.

---

## Step 3 — Push to GitHub [laptop]

The server installs itself *from GitHub*, so your settings must be there first.

```bash
cd ~/dev/subblix
git add -A
git commit -m "My media server settings"
git push
```

> The repo is public. Never commit passwords or private keys — only your
> **public** key, which is safe to share.

---

## Step 4 — Boot the installer and look around [server]

1. Plug in the USB stick, monitor and keyboard.
2. Power on and open the boot menu (usually `F12`, `F11` or `Esc`).
3. Choose the USB stick and wait for a shell prompt.

Then gather two facts:

```bash
lsblk                 # the disk: a ~500GB one, likely "sda" or "nvme0n1"
ip link               # the wired network card, e.g. "enp3s0" or "eno1"
ping -c3 github.com   # confirm you're online
```

Write down both names. `ip link` lists things like `lo`, `enp3s0`, `wlp2s0` —
you want the wired one, usually starting `en` or `eth`, showing `state UP`.
Ignore `lo`.

**If the disk isn't `sda`**, go back to `settings.nix` on your laptop, fix
`diskDevice`, and push again (Step 3) before continuing.

---

## Step 5 — Install [server]

One command:

```bash
curl -sL https://raw.githubusercontent.com/CoDen256/subblix/main/scripts/install.sh | sudo bash
```

It reads the disk from your pushed `settings.nix`, lists what's actually in the
machine, shows you exactly what will be erased, and **makes you type the disk
path back** before touching anything. If `diskDevice` doesn't match reality it
stops and tells you, without changing a thing.

<details>
<summary>Or do it by hand, if you'd rather see both steps</summary>

```bash
# 1. Partition and format (DESTROYS everything on that disk)
sudo nix --experimental-features "nix-command flakes" run github:nix-community/disko -- \
  --mode disko --flake github:YOURNAME/subblix#media

# 2. Install
sudo nixos-install --flake github:YOURNAME/subblix#media
```

</details>

The install takes a while — it compiles Jellyfin's web interface with our
subtitle patch. **10–30 minutes on this hardware is normal.** Let it run.

At the end it asks you to **set a root password**. Do it, and remember it.
This is your way in at a monitor if the network ever misbehaves. Skipping it
is how you end up with a machine nobody can log into.

---

## Step 6 — First boot [server]

```bash
reboot
```

Pull out the USB stick. Let it boot, then log in at the monitor as `root` with
the password you just set, and give your own account one too:

```bash
passwd coden        # use your username
```

### Pre-flight — check these BEFORE the monitor goes away

Once you unplug, none of this is checkable any more. Thirty seconds now saves a
lot of pain later:

```bash
systemctl status sshd                  # running?
cat /etc/ssh/authorized_keys.d/coden   # is your key really there?
systemctl status dhcpcd                # running?
ip link                                # is there an en* device, and what's its MAC?
ip addr                                # what address did it get?
```

> **There is no `~/.ssh` directory, and that's correct.** NixOS installs
> declarative keys to `/etc/ssh/authorized_keys.d/<user>`, and sshd is told to
> read both locations. Don't go hunting for `~/.ssh/authorized_keys` — it will
> never exist, and its absence means nothing is wrong.

The `ip link` MAC is worth writing down if you plan to pin the address later.

### If you're moving the machine to a different place to plug it in

You can prove SSH works before you lose the monitor, with no router involved.
Plug the server's ethernet **straight into your laptop's ethernet port** — modern
cards auto-negotiate, no crossover cable needed. Both ends get IPv6 link-local
addresses automatically, with no DHCP server:

```bash
# [laptop]
ping6 -c3 ff02::1%enp3s0          # your laptop's wired device
ssh coden@fe80::XXXX:XXXX:XXXX:XXXX%enp3s0
```

That exercises the whole chain — driver, dhcpcd, sshd, your key — while you can
still fix things on screen.

Now you can unplug the monitor and keyboard for good.

---

## Step 7 — Log in from your laptop [laptop]

You shouldn't need to know its IP address. Try these in order:

```bash
ssh coden@media.local     # mDNS - works on Linux and macOS
ssh coden@media.lan       # your router's DNS
ssh coden@media           # same thing, via the "search lan" suffix
```

Any of them should let you in with your key, no password.

### How the names work

The server announces itself two independent ways, and neither needs a static
address:

| Name | How it resolves | Works on |
|---|---|---|
| `media.local` | mDNS — the server broadcasts it directly (avahi) | Linux, macOS, iOS. Android is unreliable. |
| `media.lan` / `media` | Your router's DNS — it registers DHCP hostnames | Anything using the router for DNS, Android included |

`media.lan` works because the server tells the router its hostname when asking
for an address, and OpenWrt's dnsmasq publishes DHCP leases under the `lan`
domain automatically.

**So you don't need a static lease just to get a name.** A reserved address is
only worth doing if you want the IP itself to never change — useful for the
projector, where some Android TV devices ignore the router's DNS and need a
literal address. To set one: note the MAC from `ip link`, then in OpenWrt go to
*Network → DHCP and DNS → Static Leases* and bind it to `192.168.1.50`.

---

## Step 8 — Set the two passwords [server, over SSH]

These live **outside** the repo, because the repo is public.

```bash
# Jellyfin admin account
sudo mkdir -p /var/lib/secrets
sudo sh -c 'echo "pick-a-password" > /var/lib/secrets/jellyfin-admin-password'
sudo chmod 600 /var/lib/secrets/jellyfin-admin-password

# Network share, for copying films in
sudo smbpasswd -a coden
```

Then let Jellyfin configure itself:

```bash
sudo systemctl restart jellyfin-provision
sudo systemctl status jellyfin-provision     # should end with "Done."
journalctl -u jellyfin-provision -n 20       # see what it actually did
```

That creates your admin account, the Movies library, an API key for the
automatic library refresh, and turns on hardware video support — no setup
wizard to click through.

It's safe to run again at any time: each step checks whether it's already
done and skips only that one.

> **If you already clicked through Jellyfin's setup wizard in a browser**, the
> admin password you chose there must match the one in
> `/var/lib/secrets/jellyfin-admin-password`, or the script can't log in to
> finish the rest. It will tell you clearly if that's the case.

---

## Step 9 — (Optional) Pin the IP address

**You probably don't need this.** `media.local` and `media.lan` already work on
DHCP (Step 7). Pin the address only if you hit a device that can't resolve
either — some Android TV boxes ignore both mDNS and the router's DNS and want a
literal IP.

**Easier — reserve it on your router.** In OpenWrt: *Network → DHCP and DNS →
Static Leases*, bind the server's MAC to `192.168.1.50`. Nothing to change in
this repo, and the names keep working too.

**Or in the config** — needs the interface name from Step 4:

```nix
useDHCP = false;
staticIp = "192.168.1.50";
gateway = "192.168.1.1";
interface = "enp3s0";      # ← the real name, from `ip link`
```

Push, then rebuild (see [Everyday use](#everyday-use)).

> If you set `useDHCP = false` but leave `interface` empty, the static address
> cannot be applied. The config detects this, warns you at build time, and
> falls back to DHCP so the machine stays reachable.

---

## Step 10 — Copy some films in [laptop]

Connect to the share from your file manager:

- **Linux / macOS:** `smb://media.local/media`
- **Windows:** `\\media.local\media`

Log in with your username and the `smbpasswd` password from Step 8. Films go
in **movies**, TV series in **shows** — see the next section for how to name
them.

From a phone or browser instead: `http://media.local:8080`

Within 15 minutes the server automatically extracts subtitles from the files,
downloads missing Norwegian / German / English ones, and adds the films to
your library. To not wait:

```bash
ssh coden@media.local 'sudo systemctl start subtitle-extract'
```

---

## Step 10b — How to name and arrange your files

Jellyfin works out what everything is **from the folder and file names**. Get
this right and it finds posters, descriptions and episode ordering by itself;
get it wrong and you get a flat wall of mystery entries.

### Films → `/srv/media/movies`

```
movies/
  Blade Runner (1982)/
    Blade Runner (1982).mkv
  Der Untergang (2004)/
    Der Untergang (2004).mkv
```

A folder per film, with the **year in brackets**. The year is what makes
matching reliable — without it, remakes and common titles land on the wrong
entry.

### TV → `/srv/media/shows`

```
shows/
  Skam (2015)/
    Season 01/
      Skam S01E01.mkv
      Skam S01E02.mkv
    Season 02/
      Skam S02E01.mkv
```

`SxxEyy` in the filename is what Jellyfin reads. `Season 01` folders are
conventional and keep things tidy.

> **This is why TV needs its own library.** A "movies" library pointed at
> episodes catalogues each episode as a separate film — no series, no seasons,
> no next-episode. The two libraries are created for you by provisioning.

### Subtitles

Sidecars sit beside the video and take the language as the last part:

```
Skam S01E01.mkv
Skam S01E01.no.srt
Skam S01E01.de.srt
```

Files ending `.ext.srt` were extracted from the video by the server — leave
them alone.

### Moving files you've already added

If everything is currently loose in `movies/`, move the TV out:

```bash
ssh coden@media.local
cd /srv/media

# look before you move
ls movies/ | grep -iE 'S[0-9]{2}E[0-9]{2}'

# example: Skam
mkdir -p "shows/Skam (2015)/Season 01"
mv movies/Skam.S01E*  "shows/Skam (2015)/Season 01/"
```

Move the `.srt` files along with their video — the glob above does that
already. Then rescan:

```bash
sudo systemctl start jellyfin-provision
```

---

## Step 11 — The one manual browser setting ⚠️

**This is what makes subtitle translation work. Don't skip it.**

1. Open `http://media.local` and sign in.
2. **User icon** (top right) → **Settings** → **Subtitles**.
3. Set **Subtitle styling** to **Custom**.
4. Save.

### Why

On the default setting, Chrome draws subtitles somewhere browser extensions
cannot reach. They look completely normal on screen — your translation
extension simply sees nothing, with no error.

**This is stored in your browser, not on the server.** Repeat it on every
computer and browser profile you watch from, and again if you clear your
browsing data.

> If hover-translation ever stops working, check this first.

---

## Step 12 — Watching

**On your computer, with translation:**
`http://media.local`, play a film, hover over subtitle words.

**On the projector:**
Install the **Jellyfin** app from the Play Store on the projector and point it
at `media.lan` — or its IP, if the projector ignores your router's DNS. Better
than casting: it plays more files directly, without the server having to
convert anything.

Casting from the Jellyfin phone app also works.

> When casting, the projector draws its own subtitles, so the translation
> extension can't reach them. That's expected — translation is for watching at
> your computer.

---

## Adding films and TV: the inbox

Instead of arranging folders by hand, drop files into **`/srv/media/inbox`**.
Every 5 minutes Radarr and Sonarr look there, work out what each file is, and
move it into the library correctly named.

```
inbox/Der.Untergang.2004.1080p.BluRay.x264.mkv
   ↓
movies/Downfall (2004)/Downfall (2004) Bluray-1080p.mkv

inbox/Skam.S02E03.720p.WEBRip.x264.mkv
   ↓
shows/Skam/Season 02/Skam - S02E03 - Is There Someone You're Hiding from Us.mkv
```

Copy files there over the network share (`smb://media.local/media` → `inbox`)
or the web uploader. To not wait for the timer:

```bash
sudo systemctl start inbox-import
journalctl -u inbox-import -n 30
```

### What it can and can't work out

It decides TV vs film from the filename: anything containing `S02E03` or
`2x03` goes to Sonarr, everything else to Radarr. Then it looks the title up
online and adds it if it's not already known.

Files it can't identify are **left in the inbox** and the reason is logged —
nothing is ever deleted or moved somewhere random. Common causes:

| Log says | Means |
|---|---|
| `Unknown Movie` / `Unknown Series` | the title couldn't be matched — rename the file closer to the real title |
| `No audio tracks detected` | not a real video file |
| `Sample` | file too short, treated as a trailer |

If a film is matched to the wrong title, fix it in Radarr's web UI
(`http://media.local:7878`) and run the import again.

> **Titles come back in English.** `Der Untergang` is filed as `Downfall`,
> because that's TMDb's default title language. If you'd rather keep original
> titles, change it in Radarr: *Settings → UI → Movie Info Language*.

### The web UIs

Everything lives under one address, no port numbers to remember:

| | Where | For |
|---|---|---|
| Jellyfin | `http://media.local/` | watching |
| Radarr | `http://media.local/radarr` | films — fix a mismatch, rename, see what you have |
| Sonarr | `http://media.local/sonarr` | TV — same, plus which episodes are missing |
| Bazarr | `http://media.local/bazarr` | subtitles — search, pick, auto-download |
| File Browser | `http://media.local/files` | uploading |

The direct ports (`:7878`, `:8989`, `:6767`, `:8080`, `:8096`) all keep
working too.

All three *arr services are set up **without indexers or download clients** —
they only organise files you put in the inbox yourself.

> **Bazarr needs its base path set once, by hand.** An app behind a subpath
> has to know its own prefix or it writes links pointing at `/` and breaks as
> soon as you click something. Radarr, Sonarr and File Browser are configured
> for you. Bazarr keeps its settings in its own database, so:
>
> **Bazarr → Settings → General → Base URL** = `/bazarr`, save, then restart it
> (`sudo systemctl restart bazarr`).
>
> Until then reach it on `http://media.local:6767`.

### Adopting a library you already had

Radarr and Sonarr only know about things they imported. Files you put in
place by hand are invisible to them — and therefore invisible to Bazarr,
which gets its list from them.

**TV (already in folders):** Sonarr → Series → **Library Import** → point at
`/srv/media/shows`. It lists each folder, you confirm the match.

**Films (loose files):** Library Import will find **nothing** — it only lists
sub*folders*, and loose `.mkv` files at the top level aren't folders. It
reports success having imported zero items, which looks like a bug but isn't.

Use the inbox instead, which handles loose files:

```bash
# move a film and everything named after it, subtitles included
cd /srv/media/movies
sudo mv "The Film Name"* /srv/media/inbox/
sudo systemctl start inbox-import
journalctl -u inbox-import -n 20
```

Do one first and check the result before moving the rest.

> Subtitles travel with the video — `importExtraFiles` is turned on for you by
> provisioning. It is **off** in a stock install, which would silently leave
> every `.srt` behind in the inbox.

### Connecting Bazarr (one-time)

Bazarr needs to be pointed at the other two. Get the keys:

```bash
ssh coden@media.local arr-keys
```

Then in Bazarr → **Settings → Radarr** (and **Sonarr**): enable, set host
`127.0.0.1`, the port and API key printed above, and save.

### Bazarr subtitle languages

Bazarr → **Settings → Languages**:

1. Under *Languages Filter*, add **Norwegian**, **German** and **English**.
2. Create a *Language Profile* containing all three, and set it as the
   default for both Radarr and Sonarr.

Bazarr will then keep all three languages for everything, which is simpler
than conditioning on each film's original language — and harmless, since an
unwanted subtitle just sits unselected in the picker.

**Where to set the defaults:** Bazarr → Settings → Languages → *Default
Settings*. There are two switches there, "Series" and "Movies" — enable both
and pick your profile. This is in Bazarr, not in Radarr or Sonarr.

> Nothing to configure about subtitle format: Bazarr always writes `.srt`
> (its save path hardcodes that extension), so everything it downloads is
> readable by the hover-translate extension.

---

## Sending films over Telegram

Send a film to your own Telegram bot, from anywhere, and it lands in the inbox
and gets sorted like any other file. Up to 2 GB per film with a normal account.

### Set it up once

1. **API ID and hash:** open <https://my.telegram.org>, log in, choose
   *API development tools* and create an app. Any name will do.
2. **Bot token:** in Telegram, message **@BotFather**, send `/newbot` and
   follow the steps.
3. **On the server:**

```bash
ssh -t coden@media.local telegram-setup
```

It asks for those three values, checks them with Telegram, and shows a link.
Open the link and press *Start*: that makes you the owner. The bot ignores
everyone else.

### Use it

- **Send the film as a File, not as a Video.** Telegram may compress videos.
- The original filename is kept. If it has none, the caption is used instead,
  so write something like `Der Untergang 2004`.
- While anything is downloading, a message pinned at the top of the chat shows
  the current film, speed, time left and queue. It disappears when all is done.
- "Saved" means the file is in the inbox. If it doesn't show up in Jellyfin,
  see [what the inbox can't work out](#what-it-can-and-cant-work-out).

| Command | What it does |
|---|---|
| `/settings` | size limit, duplicates, pinned progress, delete your message when done |
| `/status` | current downloads and free space |
| `/logs` | the last 30 log lines |

Which folders the bot may use, and how much disk space it must leave free, are
in `settings.nix`. Set `enableTelegram = false` to remove it.

> Films pass through Telegram's servers, and bot chats are not end-to-end
> encrypted. For anything private, use the network share.

### Logs and control

On the server:

```bash
telegram-bot              # is it running, and what happened last
telegram-bot follow       # watch live; Ctrl+C to leave
telegram-bot errors       # only the bot's warnings and errors
telegram-bot logs 200     # the last 200 lines
telegram-bot restart      # also: start, stop
```

The logs show each film from message to inbox, followed by what the sorter did
with it. For more, turn on *Detailed logs* in `/settings`; it applies at once.

`stop` lasts until the next reboot or update. To switch the bot off for good,
set `enableTelegram = false` in `settings.nix`.

If the token leaks, send `/revoke` to @BotFather and run `telegram-setup` again
with the new one. Your `/settings` choices are kept.

---

## Finding and managing subtitles

Three mechanisms, in order of how often they act:

| | What it does | When |
|---|---|---|
| **Extractor** | pulls `.ass`/`.ssa` tracks out of video files into `.srt`, in your languages only | every 15 min |
| **Fetcher** | downloads missing Norwegian/German/English subtitles | hourly |
| **Open Subtitles plugin** | lets you search and pick a specific subtitle by hand | when you ask |

### Searching by hand

After the first provisioning run the plugin is installed but needs an account:

1. Make a free account at **opensubtitles.com** (the `.com` site, not `.org`).
2. In Jellyfin: **Dashboard → Plugins → Open Subtitles**, enter your username
   and password, and save.
3. On any film or episode: **⋮ → Search subtitles**, choose a language, and
   download the one you want.

Without the login, automatic fetching still works (it uses a different
source) — you just don't get the manual search.

### Doing it yourself

Drop a `.srt` next to the video over the network share, named
`Film Name.no.srt`, then rescan. That always wins over anything automatic.

### Which subtitle should I pick?

For hover-translation on your PC, **any plain text one works**. Avoid entries
labelled `.ass`/`SSA` — those draw as an image and the extension can't read
them. The server extracts a readable copy of those automatically; it'll be
the one ending `.ext`.

### Running the jobs now instead of waiting

```bash
sudo systemctl start subtitle-extract      # pull from video files
sudo systemctl start subtitle-fetch        # download missing ones
journalctl -u subtitle-extract -n 30       # see what happened
```

---

## Everyday use

### Change a setting

```bash
# [laptop]
git add -A && git commit -m "what changed" && git push

# [server]
ssh coden@media.local media-update
```

`media-update` pulls the repo and rebuilds. It handles sudo itself, so it works
both at a prompt and straight over SSH like that. At a prompt you can also just
type `update`.

The server also does this itself nightly at 04:30.

### Undo a bad update

```bash
ssh coden@media.local media-rollback      # or just `rollback` at a prompt
```

If it won't boot at all: attach a monitor and pick an older entry at the boot
menu. Nothing is ever destroyed — each update is a new entry.

### Check on things

```bash
media-status                           # services, timers, disk, address
```

Or individually:

```bash
systemctl status jellyfin              # is the media server up?
systemctl list-timers                  # when do the subtitle jobs next run?
journalctl -u subtitle-extract -n 50   # what did subtitle extraction do?
df -h /                                # how full is the disk?
```

---

## When things break

### Subtitle translation stopped working

1. **Check Step 11** — subtitle styling must be `Custom`. Almost always this.
2. **Force the browser to reload the player: `Ctrl+Shift+R`.** Jellyfin caches
   its own code in a service worker, so after a server update your browser can
   keep running the old version for a long time. This genuinely happens and
   looks exactly like "the patch didn't work".
3. **Try the other subtitle track.** Tracks that came as `.ass` are drawn as a
   picture and can't be read; pick the plain one the server extracted.

### You see the same language listed twice

Expected. One is built into the film, the other is the plain-text copy the
server extracted. Either plays; prefer the extracted one.

### Jellyfin opens but the Movies library is empty

Usually the library was never created — which happens if you clicked through
the setup wizard in a browser before provisioning ran.

```bash
sudo systemctl start jellyfin-provision
journalctl -u jellyfin-provision -n 20
```

If it says it can't log in, the password in
`/var/lib/secrets/jellyfin-admin-password` doesn't match the one you set in the
browser. Make them match and run it again.

If the library exists but films don't appear, check Jellyfin can read them:

```bash
ls -la /srv/media/movies
sudo -u jellyfin ls /srv/media/movies     # must not say "Permission denied"
```

### Films play but have no subtitles

```bash
journalctl -u subtitle-extract -u subtitle-fetch -n 100
```

### `media.local` doesn't resolve

Try `media.lan`, then `media`, then the IP from your router's lease list. The
two name systems are independent, so one failing doesn't mean the server is
down:

- `media.local` needs mDNS on **your** machine. On Linux check that
  `/etc/nsswitch.conf` has `mdns4_minimal` in its `hosts:` line and that
  `avahi-daemon` is running.
- `media.lan` needs your device to use the router for DNS. Phones with a
  "Private DNS" setting enabled will bypass it.

### Can't reach the server / it's not in the DHCP leases

Log in at a monitor as `root` (Step 5's password) and check:

```bash
ip addr          # does it have an address at all?
ip link          # is the network card UP?
systemctl status dhcpcd
```

If `interface` was set to a name that doesn't exist, the static address silently
fails to apply. Fix it in `settings.nix`, or set `useDHCP = true`, push, and
rebuild.

### Locked out of a headless machine

If it has no network address *and* you have no console password, you cannot get
in remotely — there's nothing listening. Recover from the USB installer. This
replaces the system but **leaves your data alone**:

```bash
# [laptop] fix settings.nix (set useDHCP = true if unsure), commit, push

# [server] boot the USB installer
lsblk
sudo mount /dev/sda3 /mnt          # the big root partition
sudo mount /dev/sda1 /mnt/boot     # the small 1G EFI one
sudo nixos-install --flake github:YOURNAME/subblix#media --root /mnt
# set a root password when prompted
reboot
```

Don't use `install.sh` here — it repartitions, which would wipe your films.

This is why Steps 5 and 6 insist on setting passwords.

### The install fails part-way through building

Usually memory pressure while building Jellyfin's web interface. Re-run the
`nixos-install` command — it resumes rather than starting over.

---

## Where everything is

| What | Where |
|---|---|
| Jellyfin (watch films) | `http://media.local` |
| Jellyfin (direct, bypasses nginx) | `http://media.local:8096` |
| File Browser (upload) | `http://media.local:8080` |
| Network share | `smb://media.local/media` |
| Films on disk | `/srv/media/movies` |
| TV on disk | `/srv/media/shows` |
| Drop new files here | `/srv/media/inbox` |
| Radarr / Sonarr / Bazarr | `/radarr` `/sonarr` `/bazarr` (or `:7878` `:8989` `:6767`) |
| Your passwords | `/var/lib/secrets/` (never in git) |

If a name doesn't resolve from some device, try `media.lan` instead, or fall
back to the IP from your router's lease list. Android in particular often
ignores `.local`.
