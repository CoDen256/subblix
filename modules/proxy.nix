{ lib, settings, ... }:
let
  # Every app behind one address, each on its own path.
  #
  # IMPORTANT: an app also has to be told its own base path, or it emits
  # absolute links to "/" and breaks the moment you click something. Radarr
  # and Sonarr get it from settings.server.urlbase in arr.nix. Bazarr and File
  # Browser have no NixOS option for it, so they're set in their own UIs --
  # see INSTALL.md. Until that's done their paths will 404 or render unstyled.
  proxyTo = port: {
    proxyPass = "http://127.0.0.1:${toString port}";
    proxyWebsockets = true;
    extraConfig = ''
      proxy_buffering off;
      proxy_read_timeout 1h;
      proxy_send_timeout 1h;
    '';
  };

  arrLocations = lib.optionalAttrs settings.enableArr {
    "/radarr" = proxyTo settings.radarrPort;
    "/sonarr" = proxyTo settings.sonarrPort;
    "/bazarr" = proxyTo settings.bazarrPort;
  };
in
lib.mkIf settings.enableHttpProxy {
  # Puts Jellyfin on plain http://media.local instead of :8096.
  #
  # `default = true` rather than naming a virtual host, because the server is
  # reached by several names — media.local (mDNS), media.lan (router DNS), and
  # its bare IP — and all of them must work. A named vhost would only answer
  # to whichever Host header you happened to pick.
  services.nginx = {
    enable = true;
    recommendedProxySettings = true;   # sets X-Forwarded-* and friends
    recommendedOptimisation = true;
    recommendedGzipSettings = true;

    virtualHosts.jellyfin = {
      default = true;
      locations = arrLocations // {
        "/files" = proxyTo settings.fileBrowserPort;

        # Jellyfin last, as the catch-all.
        "/" = (proxyTo settings.jellyfinPort) // {
          extraConfig = ''
            # Subtitle uploads and similar POSTs can exceed nginx's 1M default.
            client_max_body_size 100M;
            # Long-lived connections for the websocket and for streaming.
            proxy_read_timeout 1h;
            proxy_send_timeout 1h;
            proxy_buffering off;
          '';
        };
      };
    };
  };

  networking.firewall.allowedTCPPorts = [ 80 ];
}
