<!-- The address rebelify.ir is written into this file by tools/server/domain.py. The setting is panelDomain in frontend/branding/brand.json. -->
# The app on a server

Plain steps for putting the app on a rented server at **https://rebelify.ir**. Commands in a box marked *Windows* go into
**PowerShell** in the project folder; commands marked *server* go into the window that is logged in to the server.

**Something is wrong right now?** Section 17. In Persian, on one page: [صفحهٔ اضطراری](#19-صفحهٔ-اضطراری).

| When | What | Sections |
|---|---|---|
| Before you pay | Ask the provider, make the keys | 2, 3 |
| Setup day (an hour or two, no real data yet) | Log in, address, setup, first user, backups on both PCs, alerts, emergency certificate | 4 to 7, 10, 12, 14 |
| The day before the move | The file for the shop laptop, and a rehearsal | 15 |
| Move day (half an hour) | The shop's data moves | 15 |
| Every new version | `make-release.cmd`, `server-update.cmd` | 8 |
| Never, hopefully | Interrupted update, restore, rebuild, going back to the laptop | 9, 11, 13, 16 |
| Once, when the web shop is connected | The key, the webhook, a test, the start moment | 20 |
| About 7 weeks after setup day | Check that the certificate renewed itself | 14 |

## 1. How it fits together

- **The server** runs Ubuntu 24.04. The app answers only inside it; **nginx** is the only way in from the internet, always over https.
- **The release file** (`dist\rebel-release-<date>-<version>.tar`, about 27 MB) is made on Windows and holds everything: the code, the built
  screens and the Python packages. The server needs no GitHub, PyPI or npm, only Ubuntu's own packages (an Iranian mirror is enough).
- **Logging in to the server** works only with a key file on your computer. Passwords and the user `root` are switched off.

| On the server | Where |
|---|---|
| The app, and in it `data/shop.db` | `/srv/rebel/app` |
| Settings (address, database, certificates) | `/etc/rebel` |
| The web shop's key (only `root` can read it) | `/etc/rebel/sazito.conf` |
| The last 3 releases, for going back | `/srv/rebel/releases` |
| The backups for the PCs, and what a rebuild needs | `/srv/rebel-backups` |
| What the updates did | `/srv/rebel/app/data/logs/update-<moment>.log` |
| The app's own log | `/srv/rebel/app/data/logs/app.log` |
| Who opened which page (no search words) | `/var/log/nginx/rebel-access.log` |

## 2. Before you pay

1. Ask the provider: *Ubuntu 24.04*, full root, a fixed IPv4, ports 22, 80 and 443 open from outside, and a **web console** (VNC) that works
   when SSH does not. The console is the last way in if a key is lost.
2. Take **Ubuntu 24.04**, not 22.04: its Python is too old for the app.
3. After buying, note three things in your password manager: the server's **IP address**, the **root password**, and the login of the
   provider's panel. Never put them in this folder: the repository is public.

## 3. Make your key (once per person and computer)

A key is two files: the **private** one stays on your computer for ever, the **`.pub`** one may be given to anybody.

*Windows* (it asks for a passphrase: choose a good one and keep it in your password manager)
```powershell
mkdir -Force "$env:USERPROFILE\.ssh" | Out-Null
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\rebel_server" -C "owner laptop"
```

- **Make a spare key** the same way with the name `rebel_server_spare` and `-C "spare"`. Move both of its files to a USB stick that is not kept
  with the laptop. If the laptop is lost, this is how you get in.
- **The laptop of the shop staff** gets its own key **with a passphrase**, made on that laptop with `-C "shop staff laptop"`. Only the file
  `rebel_server.pub` is sent to you, for example over Bale. Nobody ever sends the file without `.pub`.
- If Windows says that the file exists, answer **n**: overwriting it destroys the old key.

## 4. First login, then only keys

Make the release file: double-click **`make-release.cmd`** (the first time takes some minutes). Then, with the server's IP instead of `1.2.3.4`:

*Windows* (it asks for the root password each time)
```powershell
scp "$env:USERPROFILE\.ssh\rebel_server.pub" root@1.2.3.4:owner.pub
scp dist\rebel-release-<date>-<version>.tar root@1.2.3.4:
ssh root@1.2.3.4
```
The first time it asks whether you trust the server: compare the fingerprint with the one in the provider's panel, if it shows one, then type `yes`.

**The provider put your key on the server already** (it logs you in with the key and refuses passwords)? Then add `-i "$env:USERPROFILE\.ssh\rebel_server"` after
`scp` and `ssh` in these lines. The rest is the same.

*server*
```bash
mkdir -p release && tar -xf rebel-release-*.tar -C release --strip-components=1 && cd release
bash preflight.sh
bash harden-ssh.sh add-key ~/owner.pub "owner laptop"
```
`preflight.sh` changes nothing and must end with **The app can live here.** If something is marked BAD, stop and send the text to the planning chat.

**Leave that window open.** Tell Windows the short name `rebel` for the server: run `notepad "$env:USERPROFILE\.ssh\config"` and add these lines
(save as "All files", without `.txt`):
```text
Host rebel
  HostName 1.2.3.4
  User rebeladmin
  IdentityFile ~/.ssh/rebel_server
```

*Windows, a second window* (it asks for the passphrase of your key, not for a password)
```powershell
ssh rebel
```

If you are in, add the spare key too (below) and log in with it once:
`ssh -o IdentitiesOnly=yes -i "$env:USERPROFILE\.ssh\rebel_server_spare" rebeladmin@1.2.3.4`. Then go back to the **first** window and switch passwords off. The first line is a
safety net: after 15 minutes the server takes the lock back by itself, also when your internet is gone.

*server, the first window*
```bash
systemd-run --on-active=15min --unit=rebel-ssh-undo /bin/bash /root/release/harden-ssh.sh undo
bash harden-ssh.sh lock
```
It refuses if it has not seen your key login, so it cannot lock you out. Then test `ssh rebel` once more in a new window **before** closing the
first one, with both keys. If that fails, type `bash harden-ssh.sh undo` in the first window. If both work, switch the safety net off, or the lock is gone after 15 minutes:
`systemctl stop rebel-ssh-undo.timer`.

Add the other keys (copy each with `scp FILE.pub rebel:`): `sudo bash /root/release/harden-ssh.sh add-key FILE.pub "shop staff laptop"`, and the same for
`"spare"`. After section 6 the same command is also called `sudo rebel-ssh`; `sudo rebel-ssh list` shows who can log in.

**A laptop is lost or stolen:** log in from another one and run `sudo rebel-ssh remove-key "owner laptop"` and `sudo rebel-ssh remove-backup-key owner-pc`
(the names that `list` shows).

**Nobody can log in:** open the web console in the provider's panel, log in as `root` with the root password, and run
`bash /root/release/harden-ssh.sh undo`. Then SSH works again as the provider delivered it: `root` can log in, with the password, or only with the key that the provider
put there when its image refuses passwords. Solve the problem and run `lock` again.

## 5. The address rebelify.ir

The DNS of `rebelify.ir` is at **ArvanCloud**, which goes on working when the international internet is cut. In its panel, open the domain, then the
DNS records, and add **two records**, both with the IP of the server (here `1.2.3.4`):

| Type | Name | Value | Cloud (proxy) |
|---|---|---|---|
| A | `@` | `1.2.3.4` | **off** |
| A | `www` | `1.2.3.4` | **off** |

- **The cloud must be off on both.** When it is on, visitors, the certificate and the copies on the PCs reach Arvan instead of the server.
- Remove other records of the names `@` and `www` (A, AAAA, CNAME). Leave the other records alone.
- https://www.rebelify.ir leads to https://rebelify.ir by itself. The app has only this one address.

Check it after some minutes. When the domain was moved to ArvanCloud just now, it can take a day or two.

*Windows*
```powershell
nslookup rebelify.ir
```
```powershell
nslookup www.rebelify.ir
```
The last line of **both** must be the IP of the server, and nothing else. Another IP is one of Arvan's: the cloud is still on. If it is
the old one of before, wait a little: your own network remembers it for a while.

**Another address, some day.** It is written in one place, `panelDomain` in `frontend/branding/brand.json`, and a release takes it to the server:

1. Add the two records for the new address, and check them as above.
2. On your PC, with the new address: `.venv\Scripts\python.exe -m tools.server.domain new-address.ir`. It changes the setting and the files that name the
   address (this guide too). Commit and push that, make a release and update the server (section 8). The update puts the new address and its certificate in place.
3. The trust file for emergencies is a new one: put it on every device again (section 14). On each PC with copies, replace the two files of section 10 and double-click
   `pull-backups.cmd`. Change the bookmarks. Everybody logs in again.

## 6. Set up the server

*server* (a few minutes)
```bash
sudo bash /root/release/setup.sh
```

- If Ubuntu's packages do not come (preflight said so), add `--mirror http://mirror.arvancloud.ir/ubuntu`.
- **DONE** at the end is what counts. Below it are the warnings. *"does not lead to this server yet"* means a record of section 5 is not there, or its cloud is on:
  everything else is ready; run the same line again later and it gets the certificate.
- It may be run again at any time, also from an old release: it hands over to the one of the installed version. It repairs what is not right, never touches the database, and says `Changes made: 0` when all is well.

What it does: installs nginx, the firewall (only SSH, 80 and 443), the app as a service that starts with the server and restarts after a
crash, the certificate with renewal **40 days** before its end, Ubuntu's security updates (with a restart at 04:30 when one is needed), 1 GB of
swap, and limits on the logs. Port 80 only answers Let's Encrypt and sends browsers on to https.

## 7. The first «مدیر», and a look

*server*
```bash
sudo rebel-users create
```
It asks for a username, a name and a password (nothing shows while you type). The same command with `password` or `unlock` helps somebody who
cannot log in. Then open **https://rebelify.ir**: the browser must show no warning, and the login page appears.

This user is only for trying things out, and there is no command that deletes one: give it a strong password, because the page is public. On move day the shop's data replaces everything here, **users and passwords included**; the real
accounts are made then (section 15, step 5).

https://rebelify.ir/api/health shows `{"status":"ok","db":"ok"}` when the app and its database work. It needs no login and says nothing else.

## 8. Update the app

On Windows, in the project folder, after the new version is on `main` and this folder has it (`git pull`):

1. Double-click **`make-release.cmd`** and wait for `Release : ...`.
2. Double-click **`server-update.cmd`**. It sends that file to the server (two times the passphrase of your key: for sending and for starting),
   shows what is new, and asks. Tell the others, then type `YES`.

The last message is what counts:

| Message | Meaning |
|---|---|
| `Updated to <version>` | Done. The app was away for a few seconds |
| `Already up to date` | The server has this version. Nothing was done |
| `Nothing was changed` | Refused, with the reason above it. The app kept running |
| `Rolled back to <version>` | The new version had a problem. The old version runs again and the data is as it was. Send the text to the planning chat |
| `THE ROLLBACK FAILED` | Section 9 |

**What happens** is the same nine steps as `update-rebel.cmd` on the laptop: check, integrity check, close the app, backup
(`data/backups/pre-update`), new code, its packages and screens, database changes, integrity check again, start. A failure in any of the last five
brings back the old version **and the database from the backup**. If the installed integrity check is wrong about something, the new version is tried
on a copy of the database first, and the update goes on only if everything passes there.

- **The connection may break:** once you typed `YES`, the update runs on the server by itself. `ssh -t rebel sudo rebel-update --show` shows its messages.
- **From GitHub instead of a file** (only for updates: the first setup needs the uploaded file), when GitHub can be reached from the server: add the file of `make-release.cmd` to a new release on the
  repository's page in the browser (*Releases* → *Draft a new release*), then `ssh -t rebel sudo rebel-update --from-github`. A broken download goes on
  where it stopped when you run it again.
- **Try it first:** `ssh -t rebel sudo rebel-update --rehearse FILE.tar` runs the database changes on a copy and compares every figure. The app keeps
  running and nothing changes. The file must be on the server: `scp dist\FILE.tar rebel:`.
- **After a good update** the server's own settings (nginx, the service, these commands) are brought up to the new version too, and the file you sent
  is removed. The server keeps this version, the one before it and one more.
- **An older release is refused.** A problem found later is solved with a new version, not by going back.
- **Going back anyway**, right after an update that turns out to be bad: `ssh -t rebel sudo rebel-update --undo`. It brings back the version **and the
  data** from right before the last update, so **everything entered since is lost** from the app; the database of now is kept in
  `data/backups/pre-update`. It asks first, and it works only for the last update.

### Once: the update «menu groups»

No database change and no change of any amount: the steps at the top of this section, nothing more (`rebel-update --rehearse` first, if you like).
Afterwards everybody refreshes the page once (F5), on every PC and phone, to get the new menu. A tab that was open keeps working until then.

- The menu has groups. Which ones are open is remembered on each device; the group of the page you are on opens by itself.
- The red number on «فروش» and «در انتظار متریال» is how many orders wait for materials.
- «محصولات» and the product report show, for a «ساخت هنگام فروش» product with no stock, what it costs to make today instead of the average of its last units.
  Nothing stored has changed; the drawer of the product still names the old average.

### Once: the update «units and ink»

It counts the ink in ml and the shrink wrap and the adhesive bag in grams, and then halves the ink in the recipes. No amount of money changes in the update.
Choose a quiet quarter of an hour and tell the others to save what they are typing.

**1. Make the release and rehearse it.** After `git pull` on `main`: `make-release.cmd`, then, with the file name it printed:

*Windows*
```powershell
scp dist\FILE.tar rebel:
```
```powershell
ssh -t rebel sudo rebel-update --rehearse FILE.tar
```
It must end with `REHEARSAL OK: every figure is the same before and after`, with three lines «material … is now counted in …» above it. The app keeps running. If it
ends differently, stop here: nothing was changed. Send the text to the planning chat.

**2. A backup of now, on your PC too.**
```powershell
ssh -t rebel sudo rebel-backup
```
Then double-click `pull-backups.cmd`.

**3. Update:** `server-update.cmd`, `YES`, and wait for `Updated to <version>`. The app is away for seconds.

**4. Everybody refreshes the page (F5)**, on every PC and phone, and logs in again if asked. A tab that was open over the update cannot save anything any more; it says so.
A stock count that was half typed has to be typed again. Look at «متریال»: the three have the same number × 1000 in the new unit, and the same value.

**5. The ink.** The app stays open, for the look and for the change. First look; this changes nothing:

*server*
```bash
cd /srv/rebel/app
sudo runuser -u rebel -- .venv/bin/python -m tools.scale_recipe --db data/shop.db --material 23 --factor 0.5 --preview
```
Read the lines: 0.5 -> 0.25, 1 -> 0.5, 2 -> 1. Right? Then do it, in the same folder:
```bash
sudo runuser -u rebel -- .venv/bin/python -m tools.scale_recipe --db data/shop.db --material 23 --factor 0.5 --apply
sudo rebel-backup
```
It must say `OK` and `DONE`. A save that somebody makes in the app at that moment waits a few seconds and then goes through. A page that is open shows the old amounts
until it is refreshed (F5). If it says `REFUSED` or `ROLLED BACK`, nothing was changed: send the text to the planning chat.

**6. Count the ink and record a stock count** («شمارش موجودی»). Past production took out twice the ink that was really used, so there is probably **more** in the bottles than the
app says. Until it is counted, the ink's stock, its value and its low-stock warning cannot be trusted.

**Good to know:** the quantity of a sale from before step 5 can no longer be *reduced* with «ویرایش سفارش» when its product was made from a recipe with ink; void it and enter it again.

**Going back:**
- *Only the ink, before the count:* the same two commands of step 5 with `--factor 2`.
- *Everything:* `ssh -t rebel sudo rebel-update --undo`. The version and the data are again as right before step 3, the ink too, and **what was entered since is not in the app any
  more**: so do it soon, or not at all. Everybody refreshes the page again.

**Another material later** (the shrink wrap, once its real amount is known): steps 5 and 6 with its id and its factor. The factor is the real amount ÷ the amount in the recipes, from 0.1 to 10.

## 9. An update was interrupted, or the rollback failed

**The server lost power or restarted during an update:** nothing to do. The app stays down until the server has gone back to the old version and to the
backup, which takes seconds and happens by itself when it starts. Check with `ssh -t rebel sudo rebel-update --show`: the last lines say `Rolled back to`.
Then update again.

**The app does not come back, or a message says that an update did not finish:**

*server*
```bash
sudo rebel-update --recover
```

| Last step in the log | What `--recover` does |
|---|---|
| 3 or 4 | starts the app; nothing had changed |
| 5 | puts the code back; the database was not touched |
| 6, 7 or 8 | restores the database from the backup, puts the code back, starts the old version |
| 9 | the same, unless the new version runs well: then it stays |

**`THE ROLLBACK FAILED`:** the reason is in that line; most often a full disk (`df -h /`). Solve it and run `--recover` again: it may be repeated as
often as needed. The app stays closed until it succeeds, and your data is safe in the backup that the message names. If it fails twice, change
nothing by hand and send the text to the planning chat.

## 10. Backups

Every 6 hours (00:20, 06:20, 12:20, 18:20) the server makes a checked backup in `/srv/rebel-backups/database` and keeps the last 120 (30 days). The app's own
daily backups go on as before. **What counts is the copy outside the server.** There is no backup from the provider, so the copies on your PCs are the only
thing left when the server is gone. Install them on **two PCs** at least, in two places if you can.

### On setup day, on each PC

Do this once on your PC and once on the second one. It needs Windows 10 or 11 and nothing else: no Python, no project, no administrator.

1. **The files.** On the PC with the project they are there. For another PC, put these two into one folder there (a USB stick, or a zip over Bale):
   `pull-backups.cmd` and `tools\pull_backups\pull-backups.ps1`. Keep that folder; you need it for the commands below.
2. **Install.** Double-click `pull-backups.cmd` (the same as the command `.\pull-backups.cmd`). It knows the address of the server, `rebelify.ir`.
   It makes a key of its own for this PC and sets up the copy that runs by itself. The key has no passphrase, because it works while nobody is there, and it
   can **only read the backups**: no commands, no writing, nothing else on the server.
3. **Allow this PC, once.** It says `THE SERVER DOES NOT KNOW THIS COMPUTER YET`. The key of the second PC, the file `.ssh\rebel_backup.pub` in the user folder there, is
   sent to you, for example over Bale; it is not a secret. Give each PC its own name, without spaces: `owner-pc`, `shop-staff-pc`.

   *Windows, on your PC* (for the second PC: the path of the file that was sent, and its name)
   ```powershell
   scp "$env:USERPROFILE\.ssh\rebel_backup.pub" rebel:backup.pub
   ```
   ```powershell
   ssh -t rebel sudo rebel-ssh add-backup-key backup.pub owner-pc
   ```
4. **The first copy.** Double-click `pull-backups.cmd` again. It must end with `By itself  : every 6 hours, next ...`.
5. **Check, after both PCs.** `ssh -t rebel sudo rebel-status` shows one line `copy on a PC` for each, both `ok`.

### How it goes on

- **Every 6 hours** (00:40, 06:40, 12:40, 18:40, 20 minutes after the server's own backup), and when you log in to Windows. No window opens. A PC that was off or asleep
  makes up for the missed run as soon as it is on and somebody is logged in.
- **A bad connection:** it tries four times, after 1, 5 and 15 minutes. What arrived stays, and only what is missing is fetched. A file arrives as `*.part` and gets its name
  only when it matches its checksum, so a half file never looks like a backup.
- **What stays:** everything of the last **4 weeks**, about 110 files, and the newest backup of **each Jalali month for ever** (one file a month, by the shop's time). The rest
  is deleted. The age counts from the newest copy: when the server makes no backups any more, nothing is deleted. Nothing goes because the server lost it.
- **`log.txt`** in the folder of the copies has a line for every run: `OK: 1 new, 113 backups here, newest daily-...`, or `NOT DONE` and why.
- **Who tells you when it stops:** Windows shows a warning on that PC when its newest copy is older than 26 hours, at most once a day. The server writes to the Bale
  group when **no PC at all** had everything for 24 hours (section 12). A PC reports to the server only after it has checked all files. When only one of the two
  stops, the server does not write; look at `rebel-status` now and then.

The copies are in `rebel-backups` in your user folder (`C:\Users\<you>\rebel-backups`). They are **not encrypted**, and the folder also holds the https
certificate with its private key: do not share it, and do not put it in a cloud folder.

| In PowerShell, in the folder of that file | |
|---|---|
| `.\pull-backups.cmd` | Copy now |
| `.\pull-backups.cmd -Status` | What is here, how old it is, and when it runs next |
| `.\pull-backups.cmd -Uninstall` | It no longer runs by itself. The copies stay |

A PC that is given away: `-Uninstall` there, delete the folder `rebel-backups`, and on the server `sudo rebel-ssh remove-backup-key shop-staff-pc`.

**A backup now**, for example before something big: `ssh -t rebel sudo rebel-backup`.

## 11. Put a backup back

This replaces **all** data of the app by the data of the backup. For one wrong order, correct the order instead.

*server*
```bash
sudo rebel-restore --list
sudo rebel-restore /srv/rebel-backups/database/daily-2026-12-27-061900.db
```

`--latest` takes the newest one of `rebel-backup`. For a file from a PC, copy it **and its `.sha256`** to the server first (`scp FILE FILE.sha256 rebel:`).

It first tries the backup out on a copy while the app keeps running: is it whole, is it of this app, does it need database changes, does the integrity check
pass. Then it shows the number of orders, the newest invoice and the last change, beside those of now, and asks. **Look at these figures** before
you type `RESTORE`. The app closes for some seconds.

| Message | Meaning |
|---|---|
| `RESTORED` | Done. The database from before is kept in `data/backups/before-restore` |
| `Nothing was changed` | Refused, with the reason above it. The app kept running |
| `NOT RESTORED` | The app did not start with it. It runs again with the database from before |
| `THE APP DOES NOT RUN` | Section 17, then the planning chat |
| `IT IS NOT KNOWN HOW THE RESTORE ENDED` | The server went down meanwhile. `sudo rebel-status`; if the app or its data is not right, restore again |

If the integrity check finds problems in the backup, take an older one. Only when there is no better one: `--accept-problems`.

## 12. Alerts

The server looks at itself every 5 minutes and writes to a **Bale group** when the app is down or back, a backup failed or is too old, no PC fetched the backups
for 24 hours, the disk is almost full, the certificate was not renewed or browsers do not accept it, or an update failed or was rolled back. Once the web
shop is connected (section 20), also when Sazito refuses the key, when no orders could be read for 2 hours, and when the webhook is silent. It never sends
anything else, and nothing from the data. A problem is one message, repeated once a day at most (the app being down: every 6 hours), and one more when it is over.

**Set it up, once:**

1. In Bale, open **@botfather**, send `/newbot`, and answer its questions. It gives you a **token**. Keep it in your password manager: it is a password.
2. Make a group with both of you and add the bot to it.
3. *server*
   ```bash
   sudo rebel-watch --setup
   ```
   Paste the token (nothing shows), write `/start` in the group when it says so, and choose the group. A test message arrives there; type `yes`.

If it finds no group, make the bot an administrator of the group and write `/start` there again. `sudo rebel-watch --test` sends a test message at any time.
The settings are in `/etc/rebel/alerts.conf`; to stop the messages, write `CHANNEL=off` there. When Bale cannot be reached, the messages wait and are sent later.

**A look from outside.** A server that is off cannot write to anybody. A free uptime service does that part. In Iran:
[Uptime Iran](https://uptimeiran.com/plan) (free plan: 2 monitors, 5 messages a month for each). Make an account and add one website monitor:

| Field | Value |
|---|---|
| Address | `https://rebelify.ir/api/health` |
| Method | `GET` |
| Phrase it must find | `"status":"ok"`, if the plan has this field (the free one has not) |
| Every | 5 minutes, or the shortest the plan has (free: 10) |
| Tell | your email or SMS |

Without the phrase it is as good: the page answers with `200` only when it says `"status":"ok"`; when the app is down it is `502`.
**Pause the monitor** while you try the emergency certificate (section 14): it does not know that certificate and would report the panel as down.

[UptimeRobot](https://uptimerobot.com) does the same from abroad, but reports the server as down whenever the international internet is cut.

**Everything on one page:** `ssh -t rebel sudo rebel-status`. Each line says `ok` or `BAD`. With `--check` it also runs the integrity check.

## 13. The server is gone: rebuild it from nothing

For a server that is lost, broken beyond repair, or at a provider that stopped. You need: a PC with `rebel-backups` (section 10), and an empty server with
**Ubuntu 24.04**. Reinstalling the same server from the provider's panel keeps its IP address, so the DNS stays right; that is the fastest way.

1. *Windows, on the PC with the newest copies* (`-Status` shows them). It sends the newest backup, the release and the certificate, and asks for the root password:
   ```powershell
   .\pull-backups.cmd -SendTo root@1.2.3.4
   ```
   *"REMOTE HOST IDENTIFICATION HAS CHANGED"* is right for a reinstalled server: `ssh-keygen -R 1.2.3.4`, then again.
2. It prints the lines for the server. Log in with `ssh root@1.2.3.4` and run them:
   ```bash
   mkdir -p release && tar -xf rebel-release-*.tar -C release --strip-components=1
   sudo bash release/rebuild.sh .
   ```
   Add `--mirror http://mirror.arvancloud.ir/ubuntu` if Ubuntu's packages do not come. If it stops, solve what it says and run it again.
3. It ends with the figures of the backup, `rebel-status`, and **REBUILT**. The app is online with everything up to that backup, users and passwords too.
4. If the IP is a new one: change both records at ArvanCloud (section 5). Until everybody sees it, add the line `1.2.3.4 rebelify.ir www.rebelify.ir` to
   `C:\Windows\System32\drivers\etc\hosts` on your PCs (Notepad as administrator), and remove it afterwards. The certificate came along, so there is no warning.
5. Then, without hurry: keys only (section 4 from `harden-ssh.sh` on), the alerts (section 12, with the token from your password manager), and the PCs:
   `pull-backups.cmd -NewServer` on each, and its key again with `rebel-ssh add-backup-key` (section 10).
   The web shop's key is in no backup, on purpose: `sudo rebel-sazito --setup` again (section 20). Until then new orders do not come in; what was missed is
   read afterwards.

**How long it takes.** Measured on 2026-12-27 with an empty Ubuntu 24.04 on a laptop and a backup of the usual size: **under
2 minutes** for everything the scripts do, with a fast connection to Ubuntu's packages. On the real server, count on:

| Part | Time |
|---|---|
| The provider reinstalls Ubuntu | 5 to 20 minutes, their part |
| Sending 37 MB from home | 3 minutes at 2 Mbit/s |
| `rebuild.sh` | 2 to 10 minutes, depending on the mirror |
| Reading, logging in, comparing the figures | 10 minutes |

So the goal of **one hour** holds when the IP address stays. With a new IP, the change of the two DNS records comes on top (some minutes, sometimes an hour or two); the
line in `hosts` in step 4 bridges it for your own PCs.

## 14. The certificate, and the one for emergencies

Browsers open the panel without a warning because **Let's Encrypt**, a service abroad, vouches for it. The server renews that certificate by itself 40
days before it ends. When Iran is cut off from the international internet for longer than that, it cannot, and one day every browser refuses the panel.
For that day the server can make **its own certificate**. A device accepts it only if you have put the server's **trust file** on it, which takes two
minutes per device, **once, in good times**.

The trust file is no secret, and it cannot be misused to read your other traffic: it vouches for `rebelify.ir` and the names under it, like `www.rebelify.ir`, and for nothing else.

### Once, on every PC and phone that uses the panel

1. *Windows, on your laptop*: fetch the file (`setup.sh` made it):
   ```powershell
   scp rebel:/etc/rebel/emergency.crt "$env:USERPROFILE\Downloads\panel-emergency.crt"
   ```
   Send it to the others, for example over Bale. It is valid for 10 years.
2. Install it:

| Device | Steps |
|---|---|
| **Windows** (Chrome, Edge) | In PowerShell: `certutil -user -addstore Root "$env:USERPROFILE\Downloads\panel-emergency.crt"`, and *Yes* to the warning that names `Emergency rebelify.ir`. Or by hand: double-click the file → *Install Certificate* → *Current User* → *Place all certificates in the following store* → *Browse* → **Trusted Root Certification Authorities** → *Next*, *Finish*, *Yes*. With *Automatically select the store* it lands in the wrong place and does not count |
| **Android** | *Settings* → *Security & privacy* → *More security settings* → *Encryption & credentials* → *Install a certificate* → **CA certificate** → *Install anyway* → choose the file. On Samsung: *Security and privacy* → *Other security settings* → *Install from device storage* → **CA certificate**. The names differ a little; searching the settings for "certificate" finds them. The phone needs a screen lock, and later shows a note that the network "may be monitored": that is about this file |
| **iPhone** | Open the file (in *Files* or Bale, then *Share* → *Save to Files*, and tap it there) → *Allow*. Then *Settings* → *General* → *VPN & Device Management* → *Emergency panel...* → *Install*. **And then** *Settings* → *General* → *About* → *Certificate Trust Settings* → switch it on. Without this last step it does not count |

3. **Try it once, on setup day.** Switch to the emergency certificate, open the panel on every device, and switch back:

   *Windows*
   ```powershell
   ssh -t rebel sudo rebel-certificate --emergency
   ```
   ```powershell
   ssh -t rebel sudo rebel-certificate --normal
   ```
   A device that shows a warning in between does not have the file yet, or on an iPhone the last step is missing. Close the browser completely before each try, or it
   goes on with its old connection. To be sure on a PC: the icon beside the address → *Connection is secure* → *Certificate is valid* says *Emergency rebelify.ir*.
   Pause the uptime monitor meanwhile (section 12). A message in the Bale group that the emergency certificate is not needed is right.

**One more device later, without switching the server.** All devices get the same certificate from the server, so a full try with one device alone is not possible. But what can
go wrong is on the device, and can be seen there:

| Device | It is right when |
|---|---|
| **Windows** | `certutil -user -store Root "Emergency rebelify.ir"` in PowerShell shows the certificate, and not *Object was not found* |
| **iPhone** | *Settings* → *General* → *About* → *Certificate Trust Settings* shows *Emergency rebelify.ir*, **switched on** |
| **Android** | *Encryption & credentials* → *Trusted credentials* → *User* shows it |

For the full try, switch for a minute when nobody works, as in step 3. Installing the file changes nothing else on a device: on the shop laptop, the old app and its data go on as before.

### In a long cut

`rebel-watch` writes to the group when fewer than 30 days are left and the renewal still does not work. Wait until **about 7 days** are left
(`ssh -t rebel sudo rebel-certificate` shows the date), because the internet may come back. Then:

```powershell
ssh -t rebel sudo rebel-certificate --emergency
```

- It takes a second, and nobody has to log in again. The certificate is made new each time and is good for 390 days. For more time, run the same again.
- A device without the trust file cannot open the panel now. Install the file on it; it works at that moment too.
- A server that was rebuilt (section 13) goes on with the same trust file, because the PCs keep it with the backups.
- The server goes on trying Let's Encrypt. When that has worked, the group gets a message; then run `sudo rebel-certificate --normal`.

### About 7 weeks after setup day

`ssh -t rebel sudo rebel-status` shows the days left of the certificate. They go down from 90 to 40 and must then **jump back to about 90**: the first
renewal has worked. Only then let browsers insist on https for half a year instead of one day:

```powershell
ssh -t rebel sudo bash /root/release/setup.sh --hsts 15552000
```

## 15. Move day

The shop's data goes from the **shop laptop**, where it is entered now, to the server. The shop laptop still has the old version (it has no users, and it is
**not updated** before the move). Three places have a part in it:

| Place | Part | With |
|---|---|---|
| **Shop laptop** | A last checked backup in a folder on the desktop; then the old app is closed | `close-old-laptop.cmd`, one file, in Persian |
| **Your PC** (it has the admin key, sections 3 and 4) | Checks that backup and sends it. The data of your PC has nothing to do with it and is never sent | `move-to-server.cmd` |
| **Server** | Tries it out on a copy, brings it to the new version, shows it beside what is there, and asks | `rebel-restore`, by itself |

**It cannot get lost on the way.** `shop.db` on the shop laptop is not changed, moved or deleted; the backup is checked in all three places; and closing the
old app can be undone with a double-click (section 16).

### Checklist

The day before
- [ ] `ssh -t rebel sudo rebel-status`: every line `ok`
- [ ] The newest version is on the server (section 8)
- [ ] `close-old-laptop.cmd` is on the desktop of the shop laptop, not opened yet
- [ ] The rehearsal ended with `REHEARSED in ...`
- [ ] Every device has the bookmark `https://rebelify.ir` and the trust file (section 14)

The day
- [ ] Everybody has stopped; anything new goes on paper
- [ ] Written down on the shop laptop: newest invoice, bank balance, partners' balances, the stock of three products
- [ ] Shop laptop: `close-old-laptop.cmd` said «تمام شد»
- [ ] Both files are on your PC
- [ ] Your PC: `move-to-server.cmd --file ...`: the time, the newest invoice and the last change are right; then `RESTORE`; it ended with `MOVED in ...`
- [ ] Three accounts: two «مدیر», one «بازدیدکننده»
- [ ] The figures are the same, and an invoice opens
- [ ] Both PCs fetched the new backup (`pull-backups.cmd`)
- [ ] **Go or no-go**
- [ ] Go: the discount tool on the server; then enter what is on paper

### The day before

1. Setup day is finished: `ssh -t rebel sudo rebel-status` shows `ok` in every line. If there is a newer version, put it on the server (section 8).
2. **The file for the shop laptop** is `tools\old_laptop\close-old-laptop.cmd` in the project. Put it in a zip and send it with Bale, or take it on a USB
   stick; there it goes on the **desktop**, not into the folder of the app. Nobody opens it yet. It needs nothing else, and installs nothing.
3. **Rehearse.** Ask the shop staff for the newest file of `rebel-store-manager\data\backups` (`daily-....db`; for a rehearsal it needs no `.sha256`).
   *Windows, on your PC*, in the project folder:
   ```powershell
   .\move-to-server.cmd --file "$env:USERPROFILE\Downloads\daily-2026-12-27-101500.db" --rehearse
   ```
   Nothing changes, and the copy that was sent is deleted again. It must end with `REHEARSED in ...`. If it stops, solve it today.

### The day

Choose a quiet hour. The computers need a few minutes; most of the time is for people.

**1. Everybody stops.** Close the app's tabs. On the shop laptop write down: the newest invoice number, the bank balance and the partners' balances
(Reports), and the stock of three products.

**2. Shop laptop: double-click `close-old-laptop.cmd`** and choose «بله» (Yes). If Windows warns about a downloaded file: *More info → Run anyway*, or
*Run*. It opens the app if it was closed, makes the last backup, checks it, and closes the old app. At the end it says «تمام شد» and opens the folder
`rebel-move-<date>-<time>` on the desktop, with two files: `daily-....db` and `daily-....db.sha256`.
From now on `start-rebel.cmd` and `update-rebel.cmd` there only say, in Persian, that the work is in the panel now. The originals lie beside them
(`*.before-move`). **Never rename or delete `shop.db`:** the old version would start with a new, empty one.
If it says «انجام نشد», the reason is below it, nothing was closed, and the old app opens as before. The log is `data\logs\close-old-laptop.log`.

**3. Both files come to your PC,** by USB or Bale, into one folder, with their names as they are.

**4. Your PC:**
```powershell
.\move-to-server.cmd --file "$env:USERPROFILE\Downloads\daily-2026-12-28-133657.db"
```
It checks the file and shows **when the backup was made, the newest invoice and the last change**. Compare them with step 1, on the phone with the shop. It
asks for the passphrase of your key twice; the server shows the same again beside what is there now. Right? Type `RESTORE`. Anything else cancels.
The end must be `MOVED in ...`.

**5. The three accounts.** The old data has no users, and the trial user of setup day is gone. First your own «مدیر». It asks for a username, a name and a password, which
does not show while it is typed:
```powershell
ssh -t rebel sudo rebel-users create
```
The other two are made in the app, so that nobody knows the password of somebody else: log in at https://rebelify.ir, open the users screen («کاربران»), «کاربر جدید», and
add the shop staff as «مدیر» and the third person as «بازدیدکننده» (they can see everything and change nothing). The app shows a one-time password for each, only once, good for
3 days: give it to them privately; they choose their own at the first login. (`rebel-users create` cannot make a one-time password.) Everybody can change their own password later: the
round icon of a person in the top bar → «تغییر رمز».

**6. Compare.** Open https://rebelify.ir and look at the figures of step 1; open the PDF of the last invoice. The shop staff do the same on a phone.
Then double-click `pull-backups.cmd` on both PCs: it must fetch the new backup.

**7. Go or no-go.** *Go* when the figures are the same, the invoice opens, all three can log in, and both PCs have the backup. *No-go*, for whatever
reason: section 16.

**8. After the go: the discount reasons, once.** This is step 6d of `docs/RUNNING.md`; it runs on the server now. No amount changes, only the reasons in the
discounts report. The app is closed for a minute.
*server*
```bash
sudo systemctl stop rebel
cd /srv/rebel/app
sudo runuser -u rebel -- .venv/bin/python -m tools.link_discount_reasons --db data/shop.db          # only shows what it would do
sudo runuser -u rebel -- .venv/bin/python -m tools.link_discount_reasons --db data/shop.db --apply  # does it, after a backup of its own
sudo systemctl start rebel
sudo rebel-backup
```
It must end with `OK`. If it refuses, nothing was changed: start the app and send the text to the planning chat.

**9.** Enter what is on paper. Keep the shop laptop and its data as they are for a month.

### When it stops

- **`move-to-server.cmd` stops before `RESTORE`:** nothing was changed on the server. Solve the reason and run the same again. The shop laptop stays closed
  meanwhile; if it takes longer, open the old app again (section 16, the first case).
- **`THE DATA WAS NOT MOVED`:** the reason is above it. The same applies.
- **The connection broke in the middle:** do what the window says: look at the panel. If the data is there, all is done. If not, run it again.
- **`THIS BACKUP IS NOT FROM JUST NOW`:** it is more than an hour old. Only go on if really nothing was entered since.
- **`the data in use was changed AFTER this backup`:** somebody has worked on the server already, or it is an old file. Find out which before you type `RESTORE`.

## 16. Back to the laptop

If the server is not what you hoped for, on move day or in the first month. First tell everybody to stop, then close the app on the server:
```powershell
ssh -t rebel sudo rebel-close
```
It makes a last backup, and nobody can enter anything there any more, also after a restart. (If the server cannot be reached, go on without it.)

### The old shop laptop, and nothing was entered on the server

*Shop laptop:* double-click `close-old-laptop.cmd` again. It asks whether the old app is to be opened again: «بله». Done: `start-rebel.cmd` opens it with
everything it had. (The same as a command: `close-old-laptop.cmd --undo`.)

### The old shop laptop, and something was entered on the server

The old version **cannot read the server's data** (its orders page fails), so the laptop is updated first. It takes about ten minutes and needs the internet.

1. *Your PC:* double-click `pull-backups.cmd`. Take the newest `daily-....db` **and its `.sha256`** from `rebel-backups\database` in your user folder to the shop
   laptop, on a USB stick. Is the server gone? Then the newest one that is there already.
2. *Shop laptop:* double-click `close-old-laptop.cmd` and choose «بله», as above. If that file lies in the folder of the app, move it to the desktop:
   the update refuses while a strange file is there.
3. *Shop laptop:* double-click `update-rebel.cmd`. At the end the app opens with the **old** data. Enter nothing yet.
4. *Shop laptop*, PowerShell:
   ```powershell
   cd "$env:USERPROFILE\rebel-store-manager"
   .\back-to-laptop.cmd --file "D:\daily-2026-12-30-181500.db"
   ```
   It tries the backup out on a copy and shows it beside the laptop's own data. Type `BACK`. The end must be `BACK ON THIS LAPTOP`.
5. Log in with the username and password of the panel, and compare the last invoice. The laptop's old database is kept in `data\backups\before-restore`.

- **"This backup comes from a newer version":** the server's version is not on GitHub's `main` yet. Merge it, then step 3 again.

### A laptop that has the new version

From then on, or if the app was moved from such a laptop, it is simpler. The laptop needs an admin key and the name `rebel` (sections 3 and 4) only for the
first line:

| Situation | Double-click or run |
|---|---|
| **Normal.** It closes the app on the server, takes its last backup, and puts it on the laptop with everything that was entered | `back-to-laptop.cmd` |
| The server cannot be reached, and **nothing was entered** on it | `.\back-to-laptop.cmd --as-it-was` |
| With a backup from a USB stick or from `pull-backups.cmd` | `.\back-to-laptop.cmd --file "...\daily-....db"` |

- **"Update the laptop first":** the server has a newer version. Double-click `update-rebel.cmd`, then again. Nothing was closed.
- **It failed after the server was closed:** run it again, or open the app on the server again: `ssh -t rebel sudo rebel-close --open`.

### Afterwards

- The app on the server stays closed (phones see *502 Bad Gateway*) and sends no alerts. Do not run `setup.sh` there now: it would open it.
- **To the server again, another day:** `ssh -t rebel sudo rebel-close --open`, update it if there is a newer version, then section 15 from the start. On a
  laptop with the new version, step 2 is `close-old-laptop.cmd --updated` in a PowerShell window; its users come along, so step 5 falls away.

## 17. When something is wrong

| What you see | What to do |
|---|---|
| `setup.sh` says STOPPED | Read the lines above it, fix that, run it again. What was done stays |
| The browser warns about the certificate | `sudo rebel-certificate` shows which one is in use. In the first days: run `setup.sh` again and read its warnings; usually a DNS record. In a long internet cut: section 14 |
| *502 Bad Gateway* after going back to the laptop | Right so: the app on the server is closed (section 16) |
| *502 Bad Gateway* | The app is not running: `sudo systemctl status rebel`, then `sudo systemctl restart rebel`. It comes back by itself after a crash and after a restart of the server |
| `systemctl status rebel` says *failed* | It gave up after 5 tries. `sudo journalctl -u rebel -n 50` shows why; send it to the planning chat |
| `Permission denied (publickey)` | The wrong key, or this key was never added: section 4 |
| `make-release.cmd`: *git fetch failed* or *git checkout failed*, again and again | Delete the folder `dist\work` (a working copy that it makes itself), then once more |
| `start-rebel.cmd`: *the shop's data is on the server now*, or «برنامهٔ این لپ‌تاپ بسته شده است» | Right so, since move day. Back to the laptop: section 16 |
| *An update did not finish* | `sudo rebel-update --recover` (section 9) |
| A message in the Bale group | `sudo rebel-status` shows all at once. App down: the two lines about it above. Backup failed: `sudo rebel-backup` shows why. Disk: `df -h /` |
| Bale: the web shop's **key is refused** | The key was changed or removed in Sazito's panel. Make a new one there, then `sudo rebel-sazito --setup` (section 20) |
| Bale: the web shop's orders were **not read for 2 hours** | `sudo rebel-sazito --check`. Usually Sazito or the internet is away and it goes on by itself; nothing is lost |
| Bale: the **webhook is silent** | Orders still come, up to 10 minutes later. Section 20, *When the webhook does not arrive* |
| `pull-backups.cmd`: *the server is another one* | Only after a rebuild: `pull-backups.cmd -NewServer`. If nobody rebuilt it, stop and ask the planning chat |
| `pull-backups.cmd`: *does not know the key* | The key was never added, or was removed: section 10 |

## 18. For whoever changes the code

`server/requirements.lock` is what the server installs: the versions of the laptop, resolved **on Linux** (Windows would add and leave out the
wrong packages). `tests/test_server_kit.py` fails when `requirements.txt` gets a package that is not in it. To make it again, on Ubuntu 24.04 with
`pins.txt` = the laptop's `pip list --format=freeze`: `pip install --dry-run --ignore-installed --only-binary=:all: -c pins.txt --report r.json`
followed by the packages of `requirements.txt` that are not only for tests, then one line `name==version --hash=sha256:…` per entry of `r.json`.

To try a branch without releasing it: `python -m tools.server.make_release --branch NAME`; the server takes it only with `rebel-update --trial`.

**The updater** is `tools/server/update.py`: the steps of `tools/update_app` with systemd and the release in place of Windows and npm.
`server/files/rebel-update` is the command around it, `server/activate.sh` puts a release's packages and screens in use.
- The one that runs is always the **installed** one: a fix to it helps from the update after the one that brings it. Only `activate.sh` comes from the
  release it belongs to.
- `server/files/*` are put in place **after** the new version runs. So a new version must be able to start with the service file of the one before it.
- `/srv/rebel/releases` belongs to root, because `setup.sh` runs from there as root. The updater runs as `rebel` and may only start and stop the app.
- `server/files/rebel-may-start` keeps the app down while an unfinished update lies there; `rebel-recover.service` undoes it when the server starts.

**Backups and alerts.** `server/files/rebel-backup` (root) runs `tools/server/backup.py` as `rebel` and then puts the release and the certificate beside it;
`rebel-restore` pipes the file into `tools/server/restore.py --check`, and `--apply` runs as a systemd unit of its own.
- Root never writes into, deletes from or runs anything in a folder that belongs to `rebel`: it lets `rebel` do that, or pipes the data.
- `server/files/rebel-watch` is one file that needs nothing but Python, because it runs as root. A new channel is one more function in `CHANNELS`.
- `tools/pull_backups/pull-backups.ps1` must work on a PC without the project: Windows PowerShell 5.1 only, and it is copied into `rebel-backups\program`,
  so a fix to it needs one more double-click on `pull-backups.cmd` on each PC.

**The move.** `tools/old_laptop/close-old-laptop.cmd` is the shop laptop's part: a batch line that runs the PowerShell below it, all in one file, because it is
sent to a laptop with release `e181e6c` (Windows PowerShell 5.1, nothing else). It uses that version's own `tools.run_app` and `tools.integrity_check`; on a
laptop with the new version it refuses without `--updated`, and then only writes `data/moved-to-server.json`, which `start-rebel.cmd` looks for.
`tools/server/move.py` is the PC's part and the way back, which uses the same `restore.py` as the server. Only the last words of a restore count (`RESTORED`...),
never the exit code of a connection or a service that was cut off.

**The web shop.** `server/files/rebel-sazito` only asks and saves; whether the key works is tried by `tools/server/sazito_check.py`, which is the app's own
client run as `rebel`, so there is one piece of code that talks to Sazito, and it can only read. `rebel.service` hands `/etc/rebel/sazito.conf` over with
`LoadCredential`; its `SetCredential` line is what the app gets while that file does not exist, and without it the app would not start. The app writes
`/run/rebel/sazito.json` (times, codes and a count), and `rebel-watch` judges by the times in it.

**The emergency certificate** is `server/files/rebel-certificate`: an authority of the server's own, limited to the one address (`nameConstraints`), in
`/etc/rebel/emergency`. `setup.sh` makes it once; it must never be made again while the address is the same, or every device needs a new trust file.

---

## 19. صفحهٔ اضطراری

<div dir="rtl">

این صفحه برای **همکار فروشگاه** است، برای وقتی که پنل باز نمی‌شود یا نگران داده‌ها هستید. **با هیچ‌کدام از این کارها داده‌ای پاک نمی‌شود.**

دستورها را روی لپ‌تاپ خودتان در **PowerShell** بزنید: دکمهٔ Start، بنویسید `powershell`، کلید Enter. دستور را کپی کنید، در پنجره راست‌کلیک کنید و
Enter بزنید. هر بار رمز کلید شما (passphrase) را می‌پرسد؛ موقع نوشتن چیزی دیده نمی‌شود و این طبیعی است.

### ۱. پنل کار می‌کند؟

این نشانی را باز کنید: https://rebelify.ir/api/health — اگر `"status":"ok"` دیدید، پنل سالم است و مشکل از مرورگر یا اینترنت شماست: صفحه را تازه
کنید یا با گوشی و اینترنت همراه امتحان کنید. اگر باز نشد:

</div>

```powershell
ssh -t rebel sudo rebel-status
```

<div dir="rtl">

جلوی هر خط `ok` یا `BAD` نوشته است. از خط‌هایی که `BAD` دارند عکس بگیرید و در گروه بفرستید.

| چه می‌بینید | چه کار کنید |
|---|---|
| خط `app` نوشته `BAD` | شمارهٔ ۲: راه‌اندازی دوباره |
| `Connection timed out` | اینترنت خودتان را ببینید. اگر سایت‌های دیگر باز می‌شوند، سرور خاموش است: از پنل شرکت سرور روشن یا Restart شود |
| `Permission denied` | رمز کلید اشتباه است یا این لپ‌تاپ کلید ندارد. دوباره امتحان کنید، بعد در گروه بگویید |
| مرورگر دربارهٔ گواهی یا «امن نبودن» هشدار می‌دهد | شمارهٔ ۴ |

### ۲. راه‌اندازی دوبارهٔ پنل

حدود ده ثانیه طول می‌کشد. چیزی که ذخیره شده می‌ماند؛ فقط فرم نیمه‌کاره‌ای که کسی همان لحظه پر می‌کند ممکن است لازم باشد دوباره وارد شود.

</div>

```powershell
ssh -t rebel "sudo systemctl reset-failed rebel; sudo systemctl restart rebel"
```

<div dir="rtl">

ده ثانیه صبر کنید و پنل را باز کنید. اگر باز نشد، کل سرور را یک بار راه‌اندازی کنید و سه دقیقه صبر کنید:

</div>

```powershell
ssh -t rebel sudo reboot
```

<div dir="rtl">

اگر باز هم نشد، دیگر چیزی را امتحان نکنید و در گروه خبر بدهید. سفارش‌ها را تا آن وقت روی کاغذ بنویسید.

### ۳. گرفتن پشتیبان، همین حالا

</div>

```powershell
ssh -t rebel sudo rebel-backup
```

<div dir="rtl">

خطی که با `Backup daily-` شروع می‌شود یعنی انجام شد. بعد روی **pull-backups.cmd** دوبار کلیک کنید تا یک نسخه به لپ‌تاپ شما هم بیاید. (سرور خودش هر
شش ساعت پشتیبان می‌گیرد و اگر روی لپ‌تاپ شما pull-backups نصب باشد، آن هم هر شش ساعت آن را برمی‌دارد؛ این کار فقط برای خاطرجمعی است.)

### ۴. هشدار گواهی، وقتی اینترنت بین‌الملل مدت زیادی قطع بوده

</div>

```powershell
ssh -t rebel sudo rebel-certificate --emergency
```

<div dir="rtl">

بعد از آن، دستگاه‌هایی که فایل `panel-emergency.crt` روی آن‌ها نصب شده پنل را بدون هشدار باز می‌کنند.

### این کارها را نکنید

- برنامهٔ قدیمی روی لپ‌تاپ را راه نیندازید و چیزی در آن وارد نکنید؛ داده‌های اصلی روی سرور است.
- دستورهای `rebel-restore`، `rebel-close` و `rebel-update` را بدون هماهنگی نزنید.
- هیچ رمز، کلید یا فایل پشتیبانی را برای کسی نفرستید.

</div>

---

## 20. The web shop (Sazito)

Orders of the web shop come into the panel by themselves, into «سفارش‌ها» → «از سازیتو», and a «مدیر» confirms each one. The panel only **reads** from Sazito.
There are two ways in, and both are wanted: Sazito's **webhook** tells of an order within seconds, and every 10 minutes the panel **looks** for itself.

You need three things. Keep the last two in your password manager: they are passwords.

| | What | From where |
|---|---|---|
| 1 | The shop's address, without `www` | You know it |
| 2 | The **API key** | Sazito's panel: «تنظیمات» → «توسعه‌دهندگان» → «کلید Admin API». Only the main manager sees it |
| 3 | The **webhook's token** (usually begins with `szt_wbh_`) | Sazito makes it and shows it when you save the webhook, below |

The API key can do **everything** in the shop: change prices, stock and orders. Sazito has no smaller one. So: never in a chat, an email, a screenshot or a file on a PC;
only in the password manager and, by the command below, in one file on the server that only `root` can read.

### 1. Make the webhook in Sazito's panel

In «تنظیمات» → «توسعه‌دهندگان», the part for webhooks. The form has three things (seen on 2026-12-30):

| Field | What to enter |
|---|---|
| Name | `panel`, or whatever tells you later what it is |
| Address | `https://rebelify.ir/api/hooks/sazito` (it must begin with `https`) |
| Events | «ایجاد سفارش» (`order_create`) and «به‌روزرسانی سفارش» (`order_update`), nothing else |

There is no field for a token and there are no permissions to choose. When you save, **Sazito makes the token and shows it**: copy it into the password manager at once,
it may be shown only once.

- **A webhook is already there?** A shop has only one. If it belongs to another service (accounting, SMS), do not change it: ask in the planning chat first. The panel also works without
  the webhook, up to 10 minutes later.
- Sazito calls from the moment you save. Until the server knows the token (step 2) it refuses these calls. That harms nothing: the regular reads find the orders. Afterwards look in Sazito's
  panel that the webhook is still active, and do the test of step 3.
- The panel uses only the **number** of the order from the call and reads the order itself with the key. The token arrives in the header `Webhook-Token`.
- **A new token** (the webhook was made again): `--setup` again, Enter at the address and the key, and the new token.

### 2. Enter the three on the server

*Windows*
```powershell
ssh -t rebel sudo rebel-sazito --setup
```

It asks for the address, the key and the token. **Nothing shows while you type or paste, not even the address**; that is normal (right click pastes). It tries the key, saves all three, and
restarts the app (some seconds). Use a PowerShell window from the Start menu, and switch the keyboard to **English**.

| Message | Meaning |
|---|---|
| `The key works. Saved.` | Done |
| `That is not an address like example.com` | What arrived was empty or not an address, often because the keyboard was Persian. Write the address in Notepad, copy it, and paste it with a right click |
| `Sazito does not accept this key for this address` | Nothing was saved. A wrong key, or the address of another shop. Again |
| `Sazito does not answer at this address` | A typing mistake in the address, or Sazito is away. Type `yes` only if you are sure of the address |

- **Change one of them later:** the same command; press Enter at the ones that stay. No token yet? Enter there too, and again when you have it.
- **Try the saved key:** `sudo rebel-sazito --check`. **Disconnect:** `sudo rebel-sazito --remove`; the orders that are in the panel stay.
- **The key got out** (sent somewhere by mistake, a PC was lost): make a new key in Sazito's panel first, so the old one stops working, then `--setup`.

### 3. Test the webhook, before any order comes in

1. In Sazito's panel open any old order and change its **note**; that sends `order_update` and costs nothing. (Editing the *items* of an order sends nothing.)
2. In the panel: «تنظیمات» → «سازیتو». Within a minute «آخرین خبر فوری» shows the time of now (refresh the page). No order comes in yet: the start moment is not set.

**When the webhook does not arrive,** look who knocked at the door:

*server*
```bash
sudo grep hooks/sazito /var/log/nginx/rebel-access.log | tail
```

| At the end of the lines | Meaning |
|---|---|
| No line at all | Sazito sends nothing here: look in its panel whether the webhook is active, and at the address and the events |
| `401` | It came, but with another token: `--setup` again and paste the token. Still `401`: the token comes in another header; send the text of Sazito's webhook page (**without** the token) to the planning chat |
| `301` | The address in Sazito's panel begins with `http://` or with `www`. It must be exactly the one of step 1 |
| `403` | It was not a `POST` (a visit with the browser shows this too), or the app is a version from before the web shop was connected |
| `200` | It arrived and was accepted. One change often sends two calls |
| `502` or `503` | The app was away, or too many came at once. Sazito tries again up to 5 times |

### 4. Choose the start moment

The start moment is the border: orders placed **before** it are never taken (you typed them by hand), orders placed **after** it come into the queue.

1. Choose a quiet hour. Type every order that is in Sazito up to now by hand, as always.
2. Look up in Sazito **when the last one you typed was placed**, and take a time just after it. Example: the last typed order is from 14:20, the next one does not exist yet or is from
   15:05: choose 14:30. The panel shows when an order was typed, not when it was placed. The moment after the last one was *typed* is safe too, when Sazito shows no order before it that
   nobody typed.
3. «تنظیمات» → «سازیتو» → «شروع دریافت»: day and time, «ذخیرهٔ زمان شروع».
4. From then on nobody types web shop orders by hand any more. Tell everybody.

- **Too early** is not bad: an order that was also typed by hand is marked, and you link it («قبلاً دستی ثبت شده») instead of confirming it.
- **Too late** leaves out the orders between; nobody tells you. Set an earlier moment: orders of the last 3 days then come within
  10 minutes, older ones with the long read at night.
- Do not choose a moment in a month that is already settled: such orders cannot be confirmed.

### 5. Test with an order

1. Place a cheap order in the shop and pay it (or take the first real one).
2. In the panel, «سفارش‌ها» → «از سازیتو»: it is there within a minute. If it takes up to 10 minutes, the webhook is not working: step 3.
3. The first time, say which product of the panel each item is, and which method and reason belong to the gateway and the code. The panel remembers that.
   Only the reason of a **sale price** is asked on every order that has one; «بلک فرایدی» is one click.
4. Compare the amounts with Sazito. A **real** order: «تأیید و ثبت». A **test** order: cancel it in Sazito, and put it aside in the panel («کنار گذاشتن») with a reason. Do not confirm it.
5. `ssh -t rebel sudo rebel-status`: the line `sazito` says `ok`, with the time of the last read and of the last webhook.

### Release day, in one line each

Done on 2026-12-30, with version `88146ba5`; the last line is still open.

- [x] The day before: put the API key in the password manager, and look in Sazito's panel whether a webhook is there already.
- [x] Update the server (section 8).
- [x] Make the webhook (step 1), and `sudo rebel-sazito --setup` (step 2).
- [x] Type the open orders by hand, then set the start moment (step 4): 2026-12-30, 18:00.
- [x] Test the webhook with a note (step 3): it arrived at 18:40.
- [x] `rebel-status`: every line `ok`. A backup is on the owner's PC.
- [ ] The first real order (step 5): it comes in, its products are chosen, the amounts are right, and it is confirmed.

**Going back:** `sudo rebel-sazito --remove` stops the reading at once, and orders are typed by hand again. What was confirmed stays.
On the laptop (section 16) there is no key, so nothing comes in there.
