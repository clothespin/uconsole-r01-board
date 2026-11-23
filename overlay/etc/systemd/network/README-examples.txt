Alternative: let systemd-networkd drive iwd directly (no iwctl), static IP, etc.

  # /etc/systemd/network/80-wlan.netdev
  [NetDev]
  Name=wlan0
  Kind=wlan
  [WLAN]
  SSID=MyAP
  KeyManagement=psk
  Passphrase=secret

  # /etc/systemd/network/80-wlan.network  ->  [Match] Name=wlan0 / [Network] DHCP=yes
  (requires iwd running with D-Bus, and iwd's own config left at defaults)
