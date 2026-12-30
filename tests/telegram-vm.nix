# Checks what the unit tests can't: the systemd sandbox, permissions and the
# trigger that starts sorting. Telegram itself is out of reach in a VM.
{ pkgs, settings }:
let
  # Runs inside the bot's own sandbox and uses its real `deliver`.
  probe = pkgs.writers.writePython3 "probe" {
    libraries = [ pkgs.python3Packages.telethon ];
    flakeIgnore = [ "E501" ];
  } ''
    import importlib.util
    import json
    import os
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("ingest", "${../scripts/telegram-ingest.py}")
    ingest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ingest)

    creds = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "telegram.json"
    assert json.loads(creds.read_text())["owner_id"] == 1

    part = Path(os.environ["STAGING_DIR"]) / "1.part"
    part.write_text("film")
    folder = json.loads(os.environ["FOLDERS"])[0]
    assert ingest.deliver(part, folder, "Film.mkv", False)

    for forbidden in ("${settings.moviesDir}", "${settings.showsDir}", "/etc"):
        try:
            (Path(forbidden) / "x").write_text("x")
        except OSError:
            continue
        raise SystemExit(f"could write to {forbidden}")

    Path(os.environ["SORT_TRIGGER"]).write_text("now")
  '';
in
pkgs.testers.runNixOSTest {
  name = "telegram-ingest";
  node.specialArgs = { inherit settings; };

  nodes.machine = { config, lib, ... }: {
    imports = [ ../modules/telegram.nix ../modules/users.nix ];

    systemd.tmpfiles.rules = map (d: "d ${d} 0775 ${settings.username} media - -")
      [ settings.mediaRoot settings.inboxDir settings.moviesDir settings.showsDir ];

    # Stands in for the real sorter, which needs Radarr, Sonarr and internet.
    # Like Radarr, it moves the file as another member of the media group.
    users.users.sorter = { isSystemUser = true; group = "media"; };
    systemd.services.inbox-import = {
      script = "mv ${settings.inboxDir}/*.mkv ${settings.moviesDir}/";
      serviceConfig = { Type = "oneshot"; User = "sorter"; };
    };

    systemd.services.probe = {
      inherit (config.systemd.services.telegram-ingest) environment;
      serviceConfig = config.systemd.services.telegram-ingest.serviceConfig // {
        Type = "oneshot";
        Restart = "no";
        ExecStart = lib.mkForce probe;
      };
    };
  };

  testScript = ''
    machine.wait_for_unit("multi-user.target")

    with subtest("not set up: skipped without failing"):
        machine.succeed("systemctl start telegram-ingest")
        assert machine.succeed("systemctl show -P ActiveState telegram-ingest").strip() == "inactive"
        assert machine.succeed("systemctl show -P ConditionResult telegram-ingest").strip() == "no"
        machine.fail("systemctl --failed --no-legend | grep .")

    with subtest("sandbox, delivery and sorting"):
        machine.succeed(
            "mkdir -p /var/lib/secrets",
            """echo '{"api_id": 1, "api_hash": "h", "bot_token": "1:FAKETOKEN", "owner_id": 1}' > /var/lib/secrets/telegram.json""",
            "chmod 600 /var/lib/secrets/telegram.json",
            "systemctl start probe",
        )
        machine.wait_for_file("${settings.moviesDir}/Film.mkv")
        assert machine.succeed("stat -c '%a %G' ${settings.moviesDir}/Film.mkv").strip() == "664 media"

    with subtest("no access for others"):
        machine.fail("sudo -u nobody ls /var/lib/telegram-ingest")
        machine.fail("sudo -u nobody ls ${settings.mediaRoot}/.telegram-incoming")

    with subtest("offline: the real bot keeps retrying"):
        machine.succeed("systemctl start telegram-ingest")
        machine.wait_until_succeeds("[ $(systemctl show -P NRestarts telegram-ingest) -ge 1 ]", timeout=90)
        machine.fail("journalctl -u telegram-ingest | grep -E 'ImportError|PermissionError|KeyError|OperationalError|Traceback'")

    with subtest("control command, as the normal user"):
        user = "sudo -u ${settings.username} telegram-bot "
        assert "Starting. Folders" in machine.succeed(user + "logs")
        errors = machine.succeed(user + "errors")
        assert "No connection" in errors and "Starting. Folders" not in errors
        machine.succeed(user + "status", user + "help")
        assert "Now: active" in machine.succeed(user + "restart")
        machine.fail("journalctl -u telegram-ingest | grep FAKETOKEN")

    with subtest("stops cleanly"):
        machine.wait_until_succeeds("[ $(systemctl show -P ActiveState telegram-ingest) = active ]")
        machine.sleep(2)
        machine.succeed("systemctl stop telegram-ingest")
        machine.succeed("journalctl -u telegram-ingest | grep Stopping")
        assert machine.succeed("systemctl show -P Result telegram-ingest").strip() == "success"

    with subtest("setup command is installed"):
        machine.succeed("command -v telegram-setup")
  '';
}
