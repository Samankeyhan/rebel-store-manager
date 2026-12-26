# The app on a server

Plain steps for putting the app on a rented server at **https://panel.rebelshop.ir**. Commands in a box marked *Windows* go into
**PowerShell** in the project folder; commands marked *server* go into the window that is logged in to the server.

> **Being written in four parts.** This is part 1: the release file, the first setup and safe logins. Updating, backups, restoring,
> alerts, move day and Mohanna's emergency page come with the next parts. **Do not put real data on a server before they are here.**

## 1. How it fits together

- **The server** runs Ubuntu 24.04. The app answers only inside it; **nginx** is the only way in from the internet, always over https.
- **The release file** (`dist\rebel-release-<date>-<version>.tar`, about 27 MB) is made on Windows and holds everything: the code, the built
  screens and the Python packages. The server needs no GitHub, PyPI or npm, only Ubuntu's own packages (an Iranian mirror is enough).
- **Logging in to the server** works only with a key file on your computer. Passwords and the user `root` are switched off.

| On the server | Where |
|---|---|
| The app, and in it `data/shop.db` | `/srv/rebel/app` |
| Settings (address, database) | `/etc/rebel` |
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
- **Mohanna's laptop** gets its own key **with a passphrase**, made on that laptop with `-C "mohanna laptop"`. Only the file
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

Add the other keys (copy each with `scp FILE.pub rebel:`): `sudo bash /root/release/harden-ssh.sh add-key FILE.pub "mohanna laptop"`, and the same for
`"spare"`. `sudo bash /root/release/harden-ssh.sh list` shows who can log in.

**A laptop is lost or stolen:** log in from another one and run `sudo bash /root/release/harden-ssh.sh remove-key "owner laptop"` (the name that `list` shows).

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
- It may be run again at any time. It repairs what is not right, never touches the database, and says `Changes made: 0` when all is well.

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

https://panel.rebelshop.ir/api/health shows `{"status":"ok","db":"ok"}` when the app and its database work. It needs no login and says nothing else.

## 8. When something is wrong

| What you see | What to do |
|---|---|
| `setup.sh` says STOPPED | Read the lines above it, fix that, run it again. What was done stays |
| The browser warns about the certificate | Run `setup.sh` again and read its warnings; usually the DNS record |
| *502 Bad Gateway* | The app is not running: `sudo systemctl status rebel`, then `sudo systemctl restart rebel` |
| `systemctl status rebel` says *failed* | It gave up after 5 tries. `sudo journalctl -u rebel -n 50` shows why; send it to the planning chat |
| `Permission denied (publickey)` | The wrong key, or this key was never added: section 4 |

## 9. For whoever changes the code

`server/requirements.lock` is what the server installs: the versions of the laptop, resolved **on Linux** (Windows would add and leave out the
wrong packages). `tests/test_server_kit.py` fails when `requirements.txt` gets a package that is not in it. To make it again, on Ubuntu 24.04 with
`pins.txt` = the laptop's `pip list --format=freeze`: `pip install --dry-run --ignore-installed --only-binary=:all: -c pins.txt --report r.json`
followed by the packages of `requirements.txt` that are not only for tests, then one line `name==version --hash=sha256:…` per entry of `r.json`.

To try a branch without releasing it: `python -m tools.server.make_release --branch NAME`.
