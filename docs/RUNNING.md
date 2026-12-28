# Running Rebel Store Manager every day

Plain steps for Windows. Commands are for **PowerShell**, opened in the project folder (`C:\Users\Saman\rebel-store-manager`):
open the folder in File Explorer, click the address bar, type `powershell`, press Enter.

## 1. Start and stop

- **Start:** double-click **`start-rebel.cmd`** in the project folder (or in PowerShell: `.\start-rebel.cmd`).
  A window shows what it does and stays for a few seconds. The browser opens by itself at an address like `http://localhost:8000/`.
  The window also prints the **database file in use**, the **backups folder** and the **logs folder**. Read the first lines once: they must say `data\shop.db`.
- **Stop:** double-click **`stop-rebel.cmd`** (or `.\stop-rebel.cmd`). It first makes a backup straight from the database file, so it needs no login (if that fails it tells you and still stops).
  Closing the browser tab does **not** stop the app; it keeps running quietly until you stop it or switch off the computer.
- Start it twice by accident? The second start only opens the browser again.
- The app listens only on your own computer (`127.0.0.1`). Nobody else on the network can reach it. (For a server on the internet, later: `docs/RUNNING-server.md`.)

If something is missing, the start window tells you exactly what and how to fix it (see section 8).

## 1a. Logging in and users

The app opens with a login page. **There is no ready-made username or password.** Two roles:

- **مدیر** (manager): everything, and the screen **کاربران** (users).
- **بازدیدکننده** (viewer): sees every screen and figure, changes nothing. The buttons are hidden and the server refuses as well.

**The first time** (a new install, or the day the login arrives with an update): the page says «هنوز کاربری ساخته نشده است».
Double-click **`users-rebel.cmd`**, choose 1, and type a username, your name and a password (at least 10 characters; nothing shows
while you type). Then press «تازه کردن» on the page and log in. The app can stay open meanwhile.

**More people:** make them on the screen **کاربران**. The app makes a one-time password and shows it **once**; give it to the person,
who must choose their own at the first login. The same screen gives a new password, turns a user off or on, and changes a role.
A user is never deleted, because the history of changes names them. The last active «مدیر» cannot be turned off.

**Your own password and mobile number:** the round icon at the top → «حساب من». Changing the password ends your other logins.

**A login lasts** 3 days without use, and at most 30 days. If it ends while you are typing, a login box comes over the page and what
you typed stays.

**Locked out?** After 5 wrong passwords in 15 minutes the login waits 15 minutes. `users-rebel.cmd` also unlocks a user (3) and
gives a forgotten password (2), without a login: whoever sits at this computer already has the file.

A practice copy has the users and passwords of the day it was copied. A copy from before the login has none; make one in the copy:
`.venv\Scripts\python -m tools.users --db data\restore-test\shop.db create`. The same goes for a restored backup.

## 2. Where everything is

| What | Where |
|---|---|
| **Your data (the database)** | `data\shop.db` |
| **Backups** (daily, automatic) | `data\backups\daily-YYYY-MM-DD-HHMMSS.db` |
| Older safety copies made before an update changed the database | `data\backups\shop-YYYYMMDD-HHMMSS.db` (never deleted by the app) |
| Safety copy made by `update-rebel.cmd` (newest 10 kept) | `data\backups\pre-update\daily-….db`, and `shop-failed-update-….db` after a rolled-back update |
| Safety copy made before the app changes the database (newest 60 kept) | `data\backups\pre-migration\daily-….db` |
| What an update did, step by step | `data\logs\update-<moment>.log` (and `update-state.json` while an update runs or was interrupted) |
| **Application log** (what happened, errors) | `data\logs\app.log` (+ `app.log.1` … `.5`) |
| What the server printed while starting | `data\logs\server.out.log` |
| Build log of the screens | `data\logs\build.log` |
| Check reports (if you save them) | `data\integrity-YYYY-MM-DD.txt` |

Never edit `data\shop.db` by hand (no database tools, no renaming while the app runs). The log never contains names, amounts or what you typed.

Look at the end of the log:

```powershell
Get-Content data\logs\app.log -Tail 50
```

## 3. Backups

- The app makes **one backup per day automatically**: when it starts, then it checks every hour while it is running (a backup is made only if none exists for today), and once more when you stop it.
- It keeps the **newest 60** daily backups and deletes older ones **only after a new backup was checked and found healthy**. It never deletes the `shop-…` safety copies or anything else in the folder. If a backup fails, nothing old is deleted and the failure is logged and shown.
- **Make a backup right now:** Settings → **پشتیبان‌گیری** → **پشتیبان‌گیری اکنون**. Or in PowerShell (needs no login, and works whether the app runs or not):

  ```powershell
  .venv\Scripts\python -m tools.backup
  ```

- The same card shows the last backup (time and result), how many are kept, the folder, and the newest ones.
- A backup is a complete copy of the database made in a safe way while the app is running; it is not a copy of the file.

### Copy the backups somewhere else (do this every week)

Backups next to the database protect you from mistakes, **not** from losing the computer or the disk. Copy the folder to another drive or a cloud-synced folder regularly, for example (change `D:\RebelBackups`):

```powershell
robocopy data\backups D:\RebelBackups /E
```

(`robocopy` only adds and updates files here; it does not delete anything at the destination.) The app does not upload anything anywhere.

## 4. Restore a backup (by hand, step by step)

Only if the database is damaged or you must go back to an earlier day. **Everything entered after that backup is lost.**

1. **Stop the app:** `.\stop-rebel.cmd`.
2. **Keep the broken file under a new name** (do not delete it):

   ```powershell
   Rename-Item data\shop.db shop-broken-2026-10-14.db
   ```

   (use today's date)
3. **Choose the backup** you want: `Get-ChildItem data\backups\daily-*.db | Sort-Object Name | Select-Object -Last 5` lists the newest. Copy it in as the new database (replace the file name):

   ```powershell
   Copy-Item data\backups\daily-2026-10-14-083000.db data\shop.db
   ```

4. **Start the app:** `.\start-rebel.cmd`. Check that the first lines say `data\shop.db`.
5. **Check the numbers agree with each other:**

   ```powershell
   .venv\Scripts\python -m tools.integrity_check
   ```

   The last line must be `OK` (lines marked `WARN` or `INFO` are notes, not failures; see `docs/real-use-test.md`).
6. Look at the dashboard and the last orders. When you are sure, the `shop-broken-…db` file can be kept for a while or deleted.

## 5. Prove that a restore works (do this once, on a COPY)

Nothing here touches your real data: the practice database lives in its **own folder** (`data\restore-test\`). Never put a practice copy directly in `data\`, because its backups and logs would be written into your real `data\backups`; the start script refuses that.

```powershell
New-Item -ItemType Directory data\restore-test
Copy-Item (Get-ChildItem data\backups\daily-*.db | Sort-Object Name | Select-Object -Last 1).FullName data\restore-test\shop.db
.venv\Scripts\python -m tools.integrity_check --db data\restore-test\shop.db
```

The last line should be `OK`. To also look at it in the app:

```powershell
$env:REBEL_DB = "$PWD\data\restore-test\shop.db"
.\start-rebel.cmd
```

The window prints `...\restore-test\shop.db` as the database in use. Look around, then stop it and go back to the real one:

```powershell
.\stop-rebel.cmd
Remove-Item Env:REBEL_DB
Remove-Item -Recurse -Force data\restore-test
```

(`Remove-Item Env:REBEL_DB` matters: while that variable is set, the start script uses the practice copy.)

## 5a. Look at a new version's screens on a COPY of the database

Use this to try a version (for example the consignment screens) before it replaces your app. Nothing here touches `data\shop.db` or `frontend\out`: the copy, its backups and logs, and the new screens all live in one practice folder under `data\restore-test\`.

**Does the app migrate a copy by itself?** Yes. Whenever the server starts (`start-rebel.cmd`, or `uvicorn` as below) it applies any new migration to the database named by `REBEL_DB`, after saving a copy of that file next to it (`backups\pre-migration\`), and the log says `migrations applied now: 017_consignment.sql`. You do not have to run `update-rebel --rehearse` first (it is still a good extra check, section 6). If a migration cannot apply, the server refuses to start and the copy is left as it was.

**Why not just `start-rebel.cmd`?** It serves `frontend\out`, which is built from the version you were running; it would show the old screens (it only prints a notice) and `start-rebel.cmd --rebuild` would overwrite that folder. So build the new screens into the practice folder and serve those.

With the real app stopped (`.\stop-rebel.cmd`), in the project folder, on the version to check (`git switch feat/consignment`):

```powershell
# 1. a practice copy of the newest backup, in its own folder
New-Item -ItemType Directory data\restore-test\try | Out-Null
Copy-Item (Get-ChildItem data\backups\daily-*.db | Sort-Object Name | Select-Object -Last 1).FullName data\restore-test\try\shop.db

# 2. build this version's screens into the practice folder (takes a minute or two; frontend\out is not touched)
robocopy frontend data\restore-test\try\frontend /E /XD out .next | Out-Null
Push-Location data\restore-test\try\frontend
$env:NEXT_PUBLIC_API_URL = "/api"
npm.cmd run build
Remove-Item Env:NEXT_PUBLIC_API_URL
Pop-Location

# 3. start the app on a spare port against the copy (this window stays busy; Ctrl+C stops it)
$env:REBEL_DB = "$PWD\data\restore-test\try\shop.db"
$env:REBEL_FRONTEND_DIR = "$PWD\data\restore-test\try\frontend\out"
$env:PYTHONUTF8 = "1"
.venv\Scripts\python -m uvicorn api.serve:app --host 127.0.0.1 --port 8360
```

Open http://localhost:8360/ . Check the schema line in `data\restore-test\try\logs\app.log` and run `.venv\Scripts\python -m tools.integrity_check --db data\restore-test\try\shop.db` for the report. When done, press Ctrl+C in that window, then clean up (the copy holds your real data, so delete it):

```powershell
Remove-Item Env:REBEL_DB, Env:REBEL_FRONTEND_DIR
Remove-Item -Recurse -Force data\restore-test\try
git switch main
```

## 6. Update the app (`update-rebel.cmd`)

Double-click **`update-rebel.cmd`** (or `.\update-rebel.cmd`). One command does everything, and goes back by itself if anything fails. The window stays open at the end (press a key).

It asks you once: *"The app will close now. Is anyone entering data right now? Type YES to continue; anything else cancels."* Anything but `YES` cancels and changes nothing. (`--yes` skips the question.)

What it does, in this order, and it stops at the first problem:

1. **Checks the folder:** it is on the branch `main`, no file was changed or added by hand (untracked files count), `.venv` exists, and the internet works. It shows the new commits and the new `migrations\*.sql`. Nothing new: it says "up to date" and ends.
2. **Checks the database** (`tools.integrity_check`). A `FAIL` or a check that could not run (exit code 1 or 2) normally stops the update: it will not update a database that already has problems. A `WARN` never stops it.
   One exception, because the problem may be in the check itself: if database health (check `a`) passed, the **new** version is unpacked into a temporary folder, the database is copied there, and the new version's check, database changes and check again run on that copy. Only if all three succeed does the update go on; it first names the checks that failed and writes them to the log, then asks for `YES` as usual. Anything else (a problem, an error, a timeout, a Python package that is not installed) stops it, and the real database is not touched.
3. **Closes the app** (it makes the daily backup first). It refuses if the pid file names something that is not this app, or if the database is locked.
4. **Makes a verified backup** in `data\backups\pre-update\` (the newest 10 are kept there; nothing else is ever deleted there) and writes the old version, the backup name and its sha256 into `data\logs\update-<moment>.log`.
5. `git pull --ff-only`. 6. Installs Python packages (only if `requirements.txt` changed), runs `npm ci` (only if `package-lock.json` changed), builds the screens (the build also runs `npm ci` itself when `frontend\node_modules\.bin\next.cmd` is missing, so a half-installed `node_modules` is repaired).
7. **Updates the database** in a fresh process, so the new code does it. 8. Checks the database again.
9. **Starts the app** and waits until it answers.

If step 5, 6, 7, 8 or 9 fails, it **goes back by itself**: `git reset --hard` to the old version, the pre-update backup is copied over `data\shop.db` and checked (sha256), the old screens are built, the old app is started. When `git pull` itself fails (no internet, or another program has a file open), the database is left alone: the old files are put back, files that came with the half-finished pull are removed, and the app starts again. If the new version would not start, the failed (already migrated) database is kept as `data\backups\pre-update\shop-failed-update-<moment>.db` for the planning chat. If the app answers healthy anyway (it was only slow), nothing is undone.

The last message says `Updated to <version>` (done), `Nothing was changed` (refused), or `Rolled back to <version>` (rolled back). All messages and the log are in English. Exit code 0 = done, 1 = refused or rolled back, 2 = could not run (for example no internet, or the rollback itself failed: then follow section 6a with the numbers printed in the window).

**Things to know**
- **The updater that runs is always the previous version:** it is loaded before `git pull` replaces the files. A fix to the updater takes effect on the update after the one that brings it.
- **Changed or untracked files, or another branch:** it refuses at step 1 and changes nothing (it never stashes, deletes, overwrites or switches branch). Ask the planning chat.
- **First time on a laptop that has no `update-rebel.cmd` yet** (the old way, once): write down the version first (`git rev-parse HEAD`), then `.\stop-rebel.cmd`, copy `data\shop.db` somewhere safe (for example `Copy-Item data\shop.db data\shop-before-update-tool.db`), `git pull`, `.\start-rebel.cmd --rebuild`, `.venv\Scripts\python -m tools.integrity_check`. If this first update fails: `git reset --hard <the version you wrote down>`, `.\start-rebel.cmd --rebuild`. The database is not touched by that update; the first update that changes the database goes through `update-rebel.cmd`.
- **Try it first on a copy:** `.venv\Scripts\python -m tools.update_app --rehearse data\restore-test\real\shop.db` copies that database into `data\restore-test\rehearsal-<moment>\`, runs the check, the migrations and the check again, and compares the figures before and after (rows per table, profit and loss, every material and product, settlement totals). Any difference is a failure. It never touches git, the app, `data\shop.db`, `data\backups` or `data\logs`, and it refuses a file inside `data\` (outside `data\restore-test`).

## 6a. Manual rollback (a problem found AFTER the app has been used)

<span style="color:red">**Everything entered since the update is lost.**</span> The backup was made before the update; whatever you typed afterwards (sales, purchases, expenses) exists only in the current database. Do this only if you must. Keep the current file (it is renamed, not deleted), so the planning chat can still look at it.

1. `.\stop-rebel.cmd`
2. Find the old version and the backup in the update log: `Get-Content (Get-ChildItem data\logs\update-*.log | Sort-Object Name | Select-Object -Last 1).FullName` (lines `old HEAD ...` and `backup ... sha256 ...`).
3. `Rename-Item data\shop.db shop-after-update-2026-10-22.db` (use today's date)
4. `Copy-Item data\backups\pre-update\<the backup named in the log> data\shop.db`
5. `git reset --hard <old HEAD from the log>`
6. `.\start-rebel.cmd --rebuild`, then `.venv\Scripts\python -m tools.integrity_check` (the last line must be `OK`).

## 6b. The update was interrupted (power cut, closed window)

While an update runs, `data\logs\update-state.json` says how far it got, and the log `data\logs\update-<moment>.log` has one `STEP n/9 ...` line per step. If that file is left behind, **neither a new update nor `start-rebel.cmd` starts**: code and database may not fit together. Double-click **`recover-rebel.cmd`** first (or run `.\recover-rebel.cmd`).

It first puts the files of the old version back, because a power cut can leave files empty, also those of the updater itself; it does that with a copy of the repair program that the update had put into `data\logs` before it began. Then it reads the state file, undoes the rest of what the update did, and starts the app. (`.venv\Scripts\python -m tools.update_app --recover` does the same, as long as that file itself is whole.) The last `STEP` line in the log tells where it stopped:

| Last step reached | What happened | What `--recover` does |
|---|---|---|
| 1 or 2 | nothing was changed (no state file) | nothing to recover: start the app with `start-rebel.cmd` |
| 3 or 4 | the app was closed; maybe a backup was made | only starts the app |
| 5 | the pull may have run | puts the code back; the database was not touched; starts the app |
| 6, 7 or 8 | packages, screens or the database may have changed | restores the database from the pre-update backup (checked), puts the code back, rebuilds the old screens, starts the app |
| 9 | the new version was starting | if the app answers healthy: nothing to undo; otherwise the same as 6-8 |

It refuses when the app is running (stop it first) and when the update process is still alive. When the update had **finished** and only its state file was left, it says so and removes that file; `start-rebel.cmd` and a new update do not mind such a leftover. To go back after a finished update there is only the manual rollback (6a).

## 6c. Convert INV-000144 into a consignment hand-over (once)

INV-000144 was recorded as an ordinary order (OTHER channel, PENDING) but the goods are really with the consignee (مهدیار). This tool turns it into a hand-over in the consignment section: the order leaves the sales figures, the goods are listed as «کالای نزد او», and **no stock level or cost changes** (so the stocktakes made since stay right). It also works on a closed day (the order's profit leaves that period; the closing's saved figures stay, and «تغییر از زمان بستن» shows the difference). Nothing is deleted.

It cannot run on a database that is not at the newest schema, so update first. On the shop laptop, in PowerShell, in this order:

```powershell
cd "$env:USERPROFILE\rebel-store-manager"

# 1. bring this version onto the laptop (after it is merged into main). It migrates the database itself and starts the app.
.\update-rebel.cmd

# 2. In the browser: «امانی» -> «امانت‌دار جدید», type the name, discount 30, save. Open that person's page and read N
#    from the address bar:  http://localhost:8000/consignment/view/?id=N

# 3. Stop the app (the tool refuses to write while it runs).
.\stop-rebel.cmd

# 4. DRY RUN: writes nothing. Shows the hand-over it would make, the goods out, the profit and loss change of the order's day,
#    the stock check and the integrity checks. Replace N.
.venv\Scripts\python -m tools.convert_to_consignment --db data\shop.db --invoice INV-000144 --consignee-id N

# 5. FOR REAL (same line plus --apply). It first makes data\backups\pre-convert-<time>.db and prints the path.
.venv\Scripts\python -m tools.convert_to_consignment --db data\shop.db --invoice INV-000144 --consignee-id N --apply

# 6. Start the app and look at «امانی» and at the orders list (INV-000144 is now «باطل‌شده»).
.\start-rebel.cmd
```

The last lines of step 5 are the integrity check (`OK` at the end) and the new size of `data\shop.db`. If anything is refused or fails the tool says so and the database is as it was (an `--apply` that fails after the backup leaves the backup there). To undo a conversion that went through, stop the app and restore `data\backups\pre-convert-<time>.db` as in section 4; everything entered since is lost. Running step 5 a second time is refused («already converted»). The discount defaults to the person's own; add `--discount-bps 3000` (30 %) to set it.

## 6d. Link the old discount reasons to the presets (once)

**If the shop moves to the server first, this runs there instead, after the move: `docs/RUNNING-server.md`, section 15, step 8.**

Before the presets existed the reason of a line discount was typed by hand, in many spellings ("first", "black friday + first"...). This tool gives those lines the preset the owner approved for each spelling, so the discounts report shows one row per reason. The typed text stays, and **no amount, stock or profit changes**; closed periods are not affected. Spellings that are not in the approved list are printed and left as they are.

Update first (the database must be at the newest schema). Keep the three names «خرید اول»، «بلک فرایدی» and «اعتبار» in Settings until this has run: the tool finds the presets by name and refuses if one was renamed. On the shop laptop, in PowerShell, in this order:

```powershell
cd "$env:USERPROFILE\rebel-store-manager"

# 1. Stop the app (the tool refuses to write while it runs).
.\stop-rebel.cmd

# 2. DRY RUN: writes nothing. Prints every line it would link, the totals and the integrity checks.
.venv\Scripts\python -m tools.link_discount_reasons --db data\shop.db

# 3. FOR REAL. It first makes data\backups\pre-link-reasons-<time>.db and prints the path.
.venv\Scripts\python -m tools.link_discount_reasons --db data\shop.db --apply

# 4. Start the app and look at «گزارش‌ها» -> «تخفیف‌ها».
.\start-rebel.cmd
```

Step 3 ends with the integrity check (`OK`). If anything is refused or fails the tool says so and the database is as it was. Running it a second time is refused («already linked»). To undo it, stop the app and restore the `pre-link-reasons-` backup as in section 4; everything entered since is lost.

## 7. What starts how (for the curious)

`start-rebel.cmd` runs `python -m tools.run_app`: it picks a free port (8000 first), starts **one** server process that serves both the screens and the data (the data lives under `/api`), waits until it answers, and opens the browser. The browser remembers things (an unfinished stocktake, the currency choice) **per address including the port**; if the port changes from one day to the next, the start window tells you.

Developers can still run the old two-server way (`npm run dev` in `frontend\` plus `uvicorn api.main:app` with `REBEL_DB` set to a **copy**); that is not for daily use.

## 8. When something is wrong

| The window says | Do this |
|---|---|
| "THE APP WAS NOT STARTED: an update did not finish" | Double-click `recover-rebel.cmd` (section 6b). If an update runs in another window, wait for it. |
| "THE APP WAS NOT STARTED: the shop's data is on the server now" | Right so since move day: work in the browser at the server's address. Back to this laptop: `back-to-laptop.cmd` (`docs/RUNNING-server.md`, section 16). |
| "The Python environment was not found" | In PowerShell: `python -m venv .venv` then `.venv\Scripts\pip install -r requirements.txt`; double-click start again. |
| "Python packages are missing" | `.venv\Scripts\pip install -r requirements.txt` |
| "Node.js is needed once to build the screens" | Install the **LTS** version from <https://nodejs.org> (accept the defaults), close the window, double-click start again. Node is only needed to build the screens, not to run the app. |
| "Building the screens failed" | Open `data\logs\build.log` and send the last lines to the planning chat. |
| "No free port between 8000 and 8099" | Restart the computer, or find what uses the ports: `netstat -ano \| findstr :8000`. Send the message to the planning chat. |
| "REBEL_DB points to a file that does not exist" | A leftover setting: `Remove-Item Env:REBEL_DB`, then start again. |
| "REBEL_DB … inside the real data folder" | Put the practice copy in its own folder (section 5). |
| "The server did not start" | The window prints the last log lines. Open `data\logs\server.out.log` and `data\logs\app.log` and send them to the planning chat. |
| "not running or not ours" (when stopping) | Nothing was stopped, on purpose: the recorded process is not this app any more. If the app still answers in the browser, close the python.exe it started from Task Manager. |
| The browser says the site cannot be reached | The app is not running: double-click start. |

**A port is busy:** the start script skips busy ports and the ranges Windows reserves for itself, and takes the next free one (8001, 8002 …). It prints which ones it skipped.

**The dashboard says the data check found a mismatch** («بررسی داده‌ها ناهم‌خوانی پیدا کرد»): a few seconds after every start the app runs the same checks as `tools.integrity_check`, on a temporary copy of the database (`data\shop.db.integrity-tmp.db`, removed right after). Do not delete any backup; run `.venv\Scripts\python -m tools.integrity_check`, save the report and send it to the planning chat. «بررسی کامل نشد» means the check itself could not finish; it runs again at the next start.

## 9. Do not

- Do not edit `data\shop.db` by hand, and do not put practice copies directly in `data\`.
- Do not delete `data\backups` files "to tidy up" (the app keeps the newest 60 itself); the `shop-…` copies and the `pre-update` and `pre-migration` folders are your safety net after updates.
- Do not run two copies of the app on the same database.
- Do not run the go-live reset (section 10) on the real database more than once, and never while the app runs.

## 10. Go-live reset (once, before the first real sale)

Turns the test database into a clean one: all test orders, purchases, production, expenses, postage payments, settlements, partner withdrawals, closings and stock movements are removed, stock goes to 0, product unit costs become "unknown" (the stocktake asks for them), invoice numbers restart (the first sale is `INV-000001`), the duplicate payment method DigiPay / digipay becomes one, and the audit log is archived and cleared. Products, materials (with their recipes, kits and categories), suppliers, partners, payment methods and settings stay as they are. SERVICE materials keep their unit cost.

**It can be done only once.** Afterwards the tool refuses to erase that database again (it would be real data), and says "already reset" if nothing has been entered yet.

1. **Clear the stocktake draft in every browser you use.** Open the app, go to «شمارش موجودی», and use the clear-draft button (the draft lives in the browser, per address and port; an old draft would come back with old counts, and nothing on the server stops that).
2. **Move the old invoice PDFs away** (the project's `invoices\` folder and your Downloads folder): the new invoices get the same names (`invoice_INV-000001.pdf` ...). The tool only counts and warns; it never deletes them.
3. **Stop the app:** `.\stop-rebel.cmd`. The tool refuses to run while it can see the app running (pid file, ports 8000 to 8099) or while the database is locked.
4. **Look first (changes nothing):**

   ```powershell
   .venv\Scripts\python -m tools.go_live_reset
   ```

   It rehearses the reset on a copy in memory and prints, per table, the rows before and after, the payment method merge, the counters and the result of the integrity checks. Nothing is written.
5. **Do it:**

   ```powershell
   .venv\Scripts\python -m tools.go_live_reset --apply
   ```

   It makes a verified backup first (`data\backups\pre-go-live\daily-YYYY-MM-DD-HHMMSS.db`; the app never cleans up that folder), then asks you to type `RESET shop.db`; anything else cancels. Then everything happens in one step: if any part fails, nothing changes. The old audit log is saved as `data\backups\audit-archive-golive-<moment>.jsonl`. At the end it runs the integrity check; the last line must be `OK`, with no `WARN`, `FAIL` or `INFO` lines (`d3` says SKIPPED, as always).
   Options: `--product-unit-cost zero` (instead of "unknown"), `--reset-service-costs` (also set SERVICE material costs to 0). Exit code 0 = done, 1 = refused or rolled back (nothing changed), 2 = could not run.
6. **Start the app** (`.\start-rebel.cmd`), enter the opening stock in «شمارش موجودی», then run `.venv\Scripts\python -m tools.integrity_check`. In the stocktake, type the unit cost on **every** gain: for a product the screen asks for it, for a **material it does not**, and a material gain without a cost stays at cost 0.
7. **If something is wrong** right after: stop the app and restore the `pre-go-live` backup by hand, exactly as in section 4 (copy that file in as `data\shop.db`).

Practice first on a copy in its own folder, for example `data\restore-test\golive\shop.db` (see section 5), with `--db data\restore-test\golive\shop.db`; its backup and archive then go next to the copy, never into your real `data\backups`.

### Mark a database live (when the go-live reset was never run on it)

Use this only on a database that is already in real use (it has orders) but never went through the reset above. It writes a "this is a real shop" mark into the database, so the reset tool can never erase it by mistake. It changes none of your orders, stock, money or settings. (A database that was reset keeps its mark by itself; the app also puts the mark back at start-up if part of it went missing.)

1. **Stop the app:** `.\stop-rebel.cmd`
2. **Look first (changes nothing):**

   ```powershell
   .venv\Scripts\python -m tools.go_live_reset --mark-live
   ```

   It shows how many orders there are, the first and last order day, and which marks exist. If it says "no orders" or "already marked", stop here: nothing to do.
3. **Do it:**

   ```powershell
   .venv\Scripts\python -m tools.go_live_reset --mark-live --apply
   ```

   It makes a checked backup first (in `data\backups\pre-go-live`), then asks you to type `MARK LIVE shop.db`; anything else cancels. Then it sets the mark and prints `DONE`.
4. **Start the app:** `.\start-rebel.cmd`
