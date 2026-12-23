# Reporting a security issue

Use this process for suspected unauthorized access, leaked credentials,
unsafe installation or updates, or unexpected access to Home Assistant files
through Orca ADE. Ordinary installation problems belong in a bug report.

## Contact the maintainer privately

1. Open the repository's [Security tab](https://github.com/Romichli/homeassistant-orca/security).
   If **Report a vulnerability** is available, use it to start a private report.
2. If the button is missing, use an existing private channel with the
   maintainer. If you have none, open an issue titled **Request for a private
   security contact** with only that request. Wait for a private channel before
   sharing details.

Do not post the vulnerability in an issue, pull request or discussion.
In the private report, give the app version, installation method, architecture,
impact and minimal reproduction steps using synthetic data. Mention whether
you could reproduce it with the default settings.

Never attach real pairing links or QR codes, tokens, keys, full logs, backups,
agent transcripts or configuration files, even in a private report.

## If something was exposed

- For suspected active misuse, stop the app and isolate the affected host.
  Remove any internet port forwarding to TCP 6768.
- When safe, use a trusted terminal inside the app to list devices and access
  links with `orca pair devices`. Revoke exposed links and affected or unknown
  devices with `orca pair revoke <id>`. Check the list again. For a new link,
  use `orca pair --mobile --rotate` on mobile or `orca pair --rotate` for
  desktop. Keep the replacement private. Rotation leaves paired devices connected.
  Turning off `show_pairing_on_start` stops new startup links after a restart.
  It does not revoke access.
- Revoke exposed provider credentials at the provider before replacing them
  in the app. Review changes to Core users, configuration and shared files.
  Check backups and Git history for other copies.
- If you cannot establish that the host is trustworthy, keep the app stopped
  and use a known-good backup as part of recovery.
