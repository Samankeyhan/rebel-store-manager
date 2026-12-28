# The app on a server

Plain steps for putting the app on a rented server at **https://panel.rebelshop.ir**. Commands in a box marked *Windows* go into
**PowerShell** in the project folder; commands marked *server* go into the window that is logged in to the server.

**Something is wrong right now?** Section 17. In Persian, on one page: [صفحهٔ اضطراری](#19-صفحهٔ-اضطراری).

| When | What | Sections |
|---|---|---|
| Before you pay | Ask the provider, make the keys | 2, 3 |
| Setup day (an hour or two, no real data yet) | Log in, address, setup, first user, backups on both PCs, alerts, emergency certificate | 4 to 7, 10, 12, 14 |
| The day before the move | The same version on the laptop and the server, and a rehearsal | 15 |
| Move day (half an hour) | The shop's data moves | 15 |
| Every new version | `make-release.cmd`, `server-update.cmd` | 8 |
| Never, hopefully | Interrupted update, restore, rebuild, going back to the laptop | 9, 11, 13, 16 |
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
The first time it asks whether you trust the server: type `yes`.

*server*
```bash
mkdir -p release && tar -xf rebel-release-*.tar -C release --strip-components=1 && cd release
bash preflight.sh panel.rebelshop.ir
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

If you are in, go back to the **first** window and switch passwords off:

*server, the first window*
```bash
bash harden-ssh.sh lock
```
It refuses if it has not seen your key login, so it cannot lock you out. Then test `ssh rebel` once more in a new window **before** closing the
first one. If that fails, type `bash harden-ssh.sh undo` in the first window.

Add the other keys (copy each with `scp FILE.pub rebel:`): `sudo bash /root/release/harden-ssh.sh add-key FILE.pub "shop staff laptop"`, and the same for
`"spare"`. After section 6 the same command is also called `sudo rebel-ssh`; `sudo rebel-ssh list` shows who can log in.

**A laptop is lost or stolen:** log in from another one and run `sudo rebel-ssh remove-key "owner laptop"` and `sudo rebel-ssh remove-backup-key owner-pc`
(the names that `list` shows).

**Nobody can log in:** open the web console in the provider's panel, log in as `root` with the root password, and run
`bash /root/release/harden-ssh.sh undo`. Then SSH accepts the root password again; solve the problem and run `lock` again.

## 5. The address panel.rebelshop.ir

The DNS of `rebelshop.ir` is at **Sazito**, and their support adds the record. Send them this, with the real IP:

> سلام. لطفاً برای دامنه‌ی rebelshop.ir یک رکورد A با نام panel و مقدار 1.2.3.4 اضافه کنید. رکوردهای دیگر (سایت و ایمیل) تغییر نکنند. ممنون.

Until that is done, `panel.rebelshop.ir` leads to the shop's website, because Sazito sends every unknown name there. After it is done it can take
**up to 3 hours** until everybody sees the new address. Check it:

*Windows*
```powershell
nslookup panel.rebelshop.ir
```
The last line must be the IP of the server.

## 6. Set up the server

*server* (a few minutes)
```bash
sudo bash /root/release/setup.sh --domain panel.rebelshop.ir
```

- If Ubuntu's packages do not come (preflight said so), add `--mirror http://mirror.arvancloud.ir/ubuntu`.
- **DONE** at the end is what counts. Below it are the warnings. *"does not lead to this server yet"* means the record of section 5 is not there:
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
cannot log in. Then open **https://panel.rebelshop.ir**: the browser must show no warning, and the login page appears.

This user is only for trying things out. On move day the laptop's data replaces everything here, **users and passwords included**.

https://panel.rebelshop.ir/api/health shows `{"status":"ok","db":"ok"}` when the app and its database work. It needs no login and says nothing else.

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
- **From GitHub instead of a file**, when GitHub can be reached from the server: add the file of `make-release.cmd` to a new release on the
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
daily backups go on as before. **What counts is the copy outside the server:** both PCs fetch these files every hour while they are on.

**On each PC, once.** On the laptop with the project, double-click **`pull-backups.cmd`**. On another PC, copy these two files into one folder first and
double-click the first one: `pull-backups.cmd` and `tools\pull_backups\pull-backups.ps1`. It needs nothing else, no Python and no project.

1. It asks for the address: `panel.rebelshop.ir`. Then it makes a key of its own, without a passphrase, because it works while nobody is there. That key
   can **only read the backups**: no commands, no writing, nothing else on the server.
2. It says that the server does not know this computer yet and shows the file `rebel_backup.pub`. From the shop staff's laptop that file is sent to you, for
   example over Bale. Allow it (each PC has its own name, without spaces: `owner-pc`, `shop-staff-pc`):

   *Windows, on your laptop*
   ```powershell
   scp "$env:USERPROFILE\.ssh\rebel_backup.pub" rebel:backup.pub
   ```
   ```powershell
   ssh -t rebel sudo rebel-ssh add-backup-key backup.pub owner-pc
   ```
3. Double-click `pull-backups.cmd` again. It copies everything and sets up the hourly copy: `Every hour : yes`.

The copies are in `rebel-backups` in your user folder (`C:\Users\<you>\rebel-backups`). They are **not encrypted**, and the folder also holds the https
certificate with its private key: do not share it, and do not put it in a cloud folder.

- A PC that was off copies what it missed as soon as it is on. A file counts only when it matches its checksum.
- Nothing is deleted here because the server lost it. Copies are thinned out by age: all of 14 days, one a day for 60 days, one a month for ever.
- When the newest copy is **older than 26 hours**, Windows shows a warning, at most once a day.
- `.\pull-backups.cmd -Status` (in PowerShell, in the folder of that file) shows what is here. `-Remove` instead stops the hourly copy.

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

The server looks at itself every 5 minutes and writes to a **Bale group** when the app is down or back, a backup failed or is too old (also: no PC fetched one
for 3 days), the disk is almost full, the certificate was not renewed or browsers do not accept it, or an update failed or was rolled back. It never sends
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
| Address | `https://panel.rebelshop.ir/api/health` |
| Method | `GET` |
| Phrase it must find | `"status":"ok"` |
| Every | 5 minutes, or the shortest the plan has |
| Tell | your email or SMS |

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
   sudo bash release/rebuild.sh --domain panel.rebelshop.ir .
   ```
   Add `--mirror http://mirror.arvancloud.ir/ubuntu` if Ubuntu's packages do not come. If it stops, solve what it says and run it again.
3. It ends with the figures of the backup, `rebel-status`, and **REBUILT**. The app is online with everything up to that backup, users and passwords too.
4. If the address is a new one: ask Sazito to change the record (section 5). Until everybody sees it, add the line `1.2.3.4 panel.rebelshop.ir` to
   `C:\Windows\System32\drivers\etc\hosts` on your PCs (Notepad as administrator), and remove it afterwards. The certificate came along, so there is no warning.
5. Then, without hurry: keys only (section 4 from `harden-ssh.sh` on), the alerts (section 12, with the token from your password manager), and the PCs:
   `pull-backups.cmd -NewServer` on each, and its key again with `rebel-ssh add-backup-key` (section 10).

**How long it takes.** Measured on 2026-12-27 with an empty Ubuntu 24.04 on a laptop and a backup of the usual size: **under
2 minutes** for everything the scripts do, with a fast connection to Ubuntu's packages. On the real server, count on:

| Part | Time |
|---|---|
| The provider reinstalls Ubuntu | 5 to 20 minutes, their part |
| Sending 37 MB from home | 3 minutes at 2 Mbit/s |
| `rebuild.sh` | 2 to 10 minutes, depending on the mirror |
| Reading, logging in, comparing the figures | 10 minutes |

So the goal of **one hour** holds when the IP address stays. With a new address, the DNS change at Sazito comes on top (up to 3 hours after they did it); the
line in `hosts` in step 4 bridges it for your own PCs.

## 14. The certificate, and the one for emergencies

Browsers open the panel without a warning because **Let's Encrypt**, a service abroad, vouches for it. The server renews that certificate by itself 40
days before it ends. When Iran is cut off from the international internet for longer than that, it cannot, and one day every browser refuses the panel.
For that day the server can make **its own certificate**. A device accepts it only if you have put the server's **trust file** on it, which takes two
minutes per device, **once, in good times**.

The trust file is no secret, and it cannot be misused to read your other traffic: it vouches for `panel.rebelshop.ir` and for nothing else.

### Once, on every PC and phone that uses the panel

1. *Windows, on your laptop*: fetch the file (`setup.sh` made it):
   ```powershell
   scp rebel:/etc/rebel/emergency.crt "$env:USERPROFILE\Downloads\panel-emergency.crt"
   ```
   Send it to the others, for example over Bale. It is valid for 10 years.
2. Install it:

| Device | Steps |
|---|---|
| **Windows** (Chrome, Edge) | Double-click the file → *Install Certificate* → *Current User* → *Place all certificates in the following store* → *Browse* → **Trusted Root Certification Authorities** → *Next*, *Finish*, and *Yes* to the warning |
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
   A device that shows a warning in between does not have the file yet.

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

The data moves from the **laptop where the shop uses the app now**. All commands of this section run there. That laptop needs an admin key and the name
`rebel` (sections 3 and 4); `ssh rebel` must work from it.

**It cannot get lost on the way.** Nothing on the laptop is changed or deleted; the backup is checked on both sides; and until the server has said
`RESTORED`, the laptop simply goes on.

### The day before

1. Setup day is finished: `ssh -t rebel sudo rebel-status` shows `ok` in every line.
2. **The same version on both.** On the laptop double-click `update-rebel.cmd`. For the server, `make-release.cmd` and `server-update.cmd` (section 8).
   A server that is older than the laptop refuses the data.
3. **Rehearse.** The app stays open and nothing changes, here or on the server; the copy that was sent is deleted again:
   ```powershell
   .\move-to-server.cmd --rehearse
   ```
   It must end with `REHEARSED in ...`. That is also how long the real thing will take. If it stops, solve it today.
4. Every device has the address `https://panel.rebelshop.ir` as a bookmark, and the trust file (section 14).

### The day

Choose a quiet hour. The computers need less than a minute; the times below are mostly for people, and generous. In the dry run (a copy of the shop's
data, a test server in the same room) the move took **10 seconds** and the way back **8 seconds**; over the internet add the upload of about 10 MB, twice.

| Minute | Who | What |
|---|---|---|
| 0 | Everybody | Stop entering, close the app's tabs. Anything new goes on paper |
| 0 | You | On the laptop write down: the newest invoice number, the bank balance and the partners' balances (Reports), and the stock of three products |
| 5 | You | Double-click **`move-to-server.cmd`** (or `.\move-to-server.cmd`). Type `MOVE`; the passphrase of your key twice; compare the two columns it shows and type `RESTORE` |
| 7 | The scripts | It closes the laptop's app, makes and checks the last backup, sends it, tries it out on the server and puts it in place. The end must be `MOVED in ...` |
| 8 | You | Only if it says that there is no user yet: `ssh -t rebel sudo rebel-users create` |
| 10 | You | Open https://panel.rebelshop.ir and log in **with the username and password of the laptop's app**. Compare the figures; open the PDF of the last invoice |
| 15 | Shop staff, on a phone | The same: log in, find the last order |
| 20 | Both | On each PC double-click `pull-backups.cmd`: it must fetch the new backup. `ssh -t rebel sudo rebel-status`: every line `ok` |
| 25 | Both | **Go or no-go** |
| 30 | Everybody | Enter what is on paper |

### Go or no-go

**Go** when the figures are the same on both, the invoice opens, everybody can log in, and both PCs have fetched the first backup. Then delete the
laptop's desktop shortcut. **No-go**, for whatever reason: section 16; it takes two minutes, and what was already entered on the server comes along.

- `start-rebel.cmd` on the laptop now says that the data is on the server, and does not open the app. So nobody enters an order in the old place by mistake.
- **`THE DATA WAS NOT MOVED`** or `FAILED`: the reason is above it. The laptop's app is closed but unchanged: `start-rebel.cmd` opens it again, or solve
  the reason and run `move-to-server.cmd` once more.
- **The connection broke in the middle:** do what the window says: look at the panel. If your data is there, all is done. If not, run it again.
- Keep the laptop and its data as they are for a month.

## 16. Back to the laptop

If the server is not what you hoped for, on move day or a month later. On the same laptop:

| Situation | Double-click or run |
|---|---|
| **Normal.** The server can be reached. It closes the app there, takes its last backup, and puts it on the laptop with everything that was entered | `back-to-laptop.cmd` |
| The server cannot be reached, and **nothing was entered** on it yet | `.\back-to-laptop.cmd --as-it-was` |
| The server is gone, and things were entered on it: the newest copy of `pull-backups.cmd` | `.\back-to-laptop.cmd --file "$env:USERPROFILE\rebel-backups\database\daily-....db"` |

1. Tell everybody to stop, and run it. It asks once: type `BACK`.
2. It tries the backup out on a copy, shows its figures beside those of the laptop, and puts it in place. The laptop's old database is kept in
   `data\backups\before-restore`.
3. The app opens on the laptop: `BACK ON THIS LAPTOP`. Compare the last invoice.

- **"Update the laptop first":** the server has a newer version. Double-click `update-rebel.cmd`, then again. Nothing was closed.
- **It failed after the server was closed:** run it again, or open the app on the server again: `ssh -t rebel sudo rebel-close --open`.
- The app on the server stays closed (phones see *502 Bad Gateway*), also after a restart, and sends no alerts. Do not run `setup.sh` there now: it would open it.
- **To the server again, another day:** `ssh -t rebel sudo rebel-close --open`, update it if there is a newer version, then section 15 from the start.
  The laptop's data replaces what is there.

## 17. When something is wrong

| What you see | What to do |
|---|---|
| `setup.sh` says STOPPED | Read the lines above it, fix that, run it again. What was done stays |
| The browser warns about the certificate | `sudo rebel-certificate` shows which one is in use. In the first days: run `setup.sh` again and read its warnings; usually the DNS record. In a long internet cut: section 14 |
| *502 Bad Gateway* after going back to the laptop | Right so: the app on the server is closed (section 16) |
| *502 Bad Gateway* | The app is not running: `sudo systemctl status rebel`, then `sudo systemctl restart rebel`. It comes back by itself after a crash and after a restart of the server |
| `systemctl status rebel` says *failed* | It gave up after 5 tries. `sudo journalctl -u rebel -n 50` shows why; send it to the planning chat |
| `Permission denied (publickey)` | The wrong key, or this key was never added: section 4 |
| `make-release.cmd`: *git fetch failed* or *git checkout failed*, again and again | Delete the folder `dist\work` (a working copy that it makes itself), then once more |
| `start-rebel.cmd`: *the shop's data is on the server now* | Right so, since move day. Back to the laptop: section 16 |
| *An update did not finish* | `sudo rebel-update --recover` (section 9) |
| A message in the Bale group | `sudo rebel-status` shows all at once. App down: the two lines about it above. Backup failed: `sudo rebel-backup` shows why. Disk: `df -h /` |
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

**The move.** `tools/server/move.py` is both ways. Back uses the same `restore.py` as the server. `data/moved-to-server.json` is what keeps the laptop's app
closed: `start-rebel.cmd` looks for it, and an update there starts the app only to check it. Only the last words of a restore count (`RESTORED`...), never
the exit code of a connection or a service that was cut off.

**The emergency certificate** is `server/files/rebel-certificate`: an authority of the server's own, limited to the one address (`nameConstraints`), in
`/etc/rebel/emergency`. `setup.sh` makes it once; it must never be made again while the address is the same, or every device needs a new trust file.

---

## 19. صفحهٔ اضطراری

<div dir="rtl">

این صفحه برای **همکار فروشگاه** است، برای وقتی که پنل باز نمی‌شود یا نگران داده‌ها هستید. **با هیچ‌کدام از این کارها داده‌ای پاک نمی‌شود.**

دستورها را روی لپ‌تاپ خودتان در **PowerShell** بزنید: دکمهٔ Start، بنویسید `powershell`، کلید Enter. دستور را کپی کنید، در پنجره راست‌کلیک کنید و
Enter بزنید. هر بار رمز کلید شما (passphrase) را می‌پرسد؛ موقع نوشتن چیزی دیده نمی‌شود و این طبیعی است.

### ۱. پنل کار می‌کند؟

این نشانی را باز کنید: https://panel.rebelshop.ir/api/health — اگر `"status":"ok"` دیدید، پنل سالم است و مشکل از مرورگر یا اینترنت شماست: صفحه را تازه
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
شش ساعت پشتیبان می‌گیرد و لپ‌تاپ شما هر ساعت آن را برمی‌دارد؛ این کار فقط برای خاطرجمعی است.)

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
