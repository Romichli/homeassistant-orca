# Moving Orca ADE to Romichli

**Keep the original app installed if you need its private sessions or workspaces.**
Changing repository URL creates a second installation. The existing app
continues to check its original catalog. Adding this repository does not
redirect updates or move private state.

| Repository URL | Supervisor app ID |
| --- | --- |
| `https://github.com/rboeters/homeassistant-orca` | `089f66e7_orca_ade` |
| `https://github.com/Romichli/homeassistant-orca` | `7df2a34e_orca_ade` |

Supervisor [hashes the lowercase URL](https://github.com/home-assistant/supervisor/blob/main/supervisor/store/utils.py)
and [prefixes the app slug](https://github.com/home-assistant/supervisor/blob/main/supervisor/store/data.py).
Use the exact URL above without a trailing slash or `.git`. A local copy has
a different ID too.

## Before switching

1. Finish active tasks. Save work and verify that each repository has a
   recoverable copy outside the app. Check uncommitted files, untracked
   files, local branches and linked worktrees. A worktree under a shared
   folder may still depend on a Git directory inside the old app.
2. Record the old version, network settings, selected agents, startup and
   watchdog settings. Keep credentials private. Make an encrypted
   [Home Assistant backup](https://www.home-assistant.io/common-tasks/general/#backups)
   that includes the old app, Home Assistant configuration and shared files.
   Save it off the host with the recovery key stored separately. Test restore
   on an isolated system. Allow space for both installations and downloads.
3. Review the [app mounts](https://developers.home-assistant.io/docs/apps/configuration/#folders).
   Each app has its own options, `/config` and private `/data`. This includes
   Orca sessions, local project copies, pairings and agent logins. A backup
   of the old app is for its original ID. Do not edit archive paths or copy
   private state between IDs. Server binaries and caches may download again.
   Both apps can change the same `/homeassistant` and `/share` files.

## Switch and verify

1. Disable the old app's watchdog and start on boot, then stop it.
   Keep the app and its repository. Never run both servers on TCP 6768
   or let both agents edit the same files.
2. Follow the [installation instructions](README.md#install). Verify the
   new ID before starting. Configure the new app manually and review any
   custom instructions or skills before reusing them. Sign in again and pair
   clients privately. Do not expose port 6768 to the internet.
3. Check startup, terminal access, the expected projects and agent status.
   Recreate workspaces, PR watches and scheduled tasks only after checking
   for duplicates. Existing clones keep their old remote. For development,
   make a fresh clone of the new repository and check its remote before
   pushing. Update references to the old app ID in automations.
4. Disable pairing on startup, verify reconnection after restarting the new
   app, then enable the desired watchdog and boot settings. Back up the
   new app separately. Use its own app page for future updates.

## Roll back

Disable startup and watchdog on the new app and stop it. Review changes
to shared files before restarting the original app. Restore its previous
boot and watchdog settings and reconnect with the original pairing.
If necessary, restore the original app by its original ID from the tested
backup. Restoring shared data can overwrite newer changes. Save those
changes first. Keep both backups until the rollback window has passed.
