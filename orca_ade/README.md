# Orca ADE for Home Assistant

Run the Orca server on your Home Assistant host. Pair the Orca desktop or
mobile client to work on projects in `/share/projects` or maintain your Home
Assistant configuration with coding agents. The optional [Orca browser](DOCS.md#experimental-orca-browser)
streams web pages to the paired mobile app while the desktop is off. The
server has no web interface for connecting to Orca.
Requires Home Assistant OS with Supervisor 2026.07.1 or later.

**Before installing**, decide whether you trust the selected agents and
paired devices with administrator access to your home. Agents run as root in
the app, can call the Home Assistant Core API as an administrator and can
change files in `/homeassistant`, `/config` and `/share`. AppArmor is disabled.
Keep Protection mode on and make an encrypted backup first.

- Use a private network. Never forward TCP port **6768** to the internet.
- The first start downloads Orca, OpenCode, Pi and Codex by default. Choose
  agents in **Configuration** before starting. You supply any provider accounts.
  Allow several minutes for downloads and keep several GiB free.
- For a phone, keep mobile pairing enabled. For desktop, turn it off before
  starting. Keep the pairing link, QR code and logs private.
- After pairing, turn off **Show pairing link at startup**, save and restart
  the app. Paired devices keep their access.

See **Documentation** for setup, recovery and troubleshooting.

This is an independent community project.
