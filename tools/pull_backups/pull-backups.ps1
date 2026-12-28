<#
Keeps copies of the server's backups on this computer (docs\RUNNING-server.md). pull-backups.cmd starts it; the first run sets it up, and from
then on Windows runs it every 6 hours, without a window. A run that was missed (off, asleep) is made up for as soon as the computer is on.

  pull-backups.cmd                    copy what is new now (the first time: install)
  pull-backups.cmd -Status            what is here, how old it is, and when it runs next
  pull-backups.cmd -Uninstall         no longer copy by itself (the copies stay)
  pull-backups.cmd -SendTo root@IP    send what a rebuild needs to an empty server
  pull-backups.cmd -NewServer         the server was rebuilt: accept its new identity

It logs in with a key of its own that can only read the backups. A file arrives as *.part and gets its name only when it matches its checksum.
Copies of the last 4 weeks all stay, and of every Jalali month the newest one stays for ever; the others are deleted. Ages count from
the newest copy, so nothing goes while the server makes none. When all is here it logs in once
more, as a user that can do nothing: that is how the server knows (rebel-watch). log.txt in the folder of the copies has a line for every run.
It uses nothing but Windows, no Python. Exit codes: 0 done, 1 not done (the server was not reached, or not allowed yet), 2 it could not run.
#>
param([string]$Server, [int]$Port, [string]$Folder, [string]$SendTo, [switch]$Status, [switch]$NewServer, [Alias('Remove')][switch]$Uninstall,
      [switch]$Quiet, [switch]$NoTask, [string]$SshFolder)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2

$DOMAIN = 'rebelify.ir'                # written here by tools/server/domain.py; the setting is in frontend/branding/brand.json
$KEEP_DAYS = 28
$JALALI = New-Object System.Globalization.PersianCalendar
$ALWAYS = 8                            # the newest ones stay whatever the clock says
$RELEASE_COUNT = 2
$EVERY_HOURS = 6; $AT_MINUTE = 40      # the server makes its backups at 00:20, 06:20, 12:20 and 18:20
$PATIENT = 60, 300, 900                # seconds between the tries, when nobody is waiting for it
$IN_A_HURRY = 10, 30                   # and when somebody is
$NO_USE = 'does not know the key|another one than before'   # trying again does not help
$OLD_HOURS = 26; $FAILURES = 3         # when to warn: the newest copy is this old, and this many runs in a row did not work
$LOG_LINES = 500
$TASK_NAME = 'rebel-backups'
$BACKUP_NAME = '^daily-(\d{4}-\d{2}-\d{2}-\d{6})\.db$'
$RELEASE_NAME = '^rebel-release-[\w.-]+\.tar$'
$UTF8 = New-Object System.Text.UTF8Encoding $false

function Get-Moment([string]$Name) {
    if ($Name -match $BACKUP_NAME) { return [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd-HHmmss', [cultureinfo]::InvariantCulture) }
}

# '1405-10' of a backup. The names have the shop's time (Tehran), whatever the clock and the time zone of this computer.
function Get-JalaliMonth([datetime]$Moment) { return '{0:0000}-{1:00}' -f $JALALI.GetYear($Moment), $JALALI.GetMonth($Moment) }

# Which of these backups are worth keeping: the last 4 weeks, and the newest one of each Jalali month. Ages count from the newest backup, so a wrong clock of this computer deletes nothing.
function Select-Kept([string[]]$Names, [datetime]$Now) {
    $sorted = @($Names | Where-Object { $_ -match $BACKUP_NAME } | Sort-Object -Descending)
    if (-not $sorted) { return }
    $from = Get-Moment $sorted[0]
    if ($from -gt $Now.AddDays(1)) { $from = $Now }
    $number = 0; $months = @{}
    foreach ($name in $sorted) {   # the newest first, so the first one of a month is its newest
        $number++; $moment = Get-Moment $name; $month = Get-JalaliMonth $moment
        if ($number -le $ALWAYS -or -not $months[$month] -or ($from - $moment).TotalDays -le $KEEP_DAYS) { $name }
        $months[$month] = $true
    }
}

function Say([string]$Text) {
    if (-not $Quiet) { Write-Host $Text }
    Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Text" -Encoding UTF8
}

function Read-Json([string]$Path) {
    $data = @{}
    if (Test-Path -LiteralPath $Path) {
        try { (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $data[$_.Name] = $_.Value } } catch { }
    }
    return $data
}

function Write-Json([string]$Path, $Data) {
    [IO.File]::WriteAllText("$Path.new", ($Data | ConvertTo-Json), $UTF8)
    Move-Item -LiteralPath "$Path.new" -Destination $Path -Force
}

# Runs commands on the server's folder of backups. Returns its exit code and what it said.
function Invoke-Sftp([string[]]$Commands, [string]$As = 'backups') {
    $batch = Join-Path $Program 'batch.txt'; $out = Join-Path $Program 'out.txt'; $err = Join-Path $Program 'err.txt'
    [IO.File]::WriteAllText($batch, ($Commands -join "`n") + "`n", $UTF8)
    $arguments = "-F `"$SshConfig`" -b `"$batch`" $As"
    $run = Start-Process -FilePath $Sftp -ArgumentList $arguments -WorkingDirectory $Incoming -NoNewWindow -Wait -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    return @{ Code = $run.ExitCode; Out = @(Get-Content -LiteralPath $out -Encoding UTF8); Err = (@(Get-Content -LiteralPath $err -Encoding UTF8) -join "`n") }
}

function Get-Why([string]$Text) {
    if ($Text -match 'IDENTIFICATION HAS CHANGED|Host key verification failed') { return 'the server is another one than before. Only if you know that it was rebuilt: pull-backups.cmd -NewServer' }
    if ($Text -match 'Permission denied') { return 'the server does not know the key of this computer (yet)' }
    if ($Text -match 'Could not resolve') { return 'the address was not found: no internet, or a mistake in the address' }
    if ($Text -match 'timed out|refused|unreachable|Connection (closed|reset)|Network') { return 'the server did not answer' }
    return ($Text -split "`n" | Where-Object { $_.Trim() } | Select-Object -Last 1)
}

function Test-Whole([string]$Path, [string]$Suffix = '') {
    if (-not (Test-Path -LiteralPath "$Path$Suffix") -or -not (Test-Path -LiteralPath "$Path.sha256$Suffix")) { return $false }
    $expected = ([string](Get-Content -LiteralPath "$Path.sha256$Suffix" -TotalCount 1)).Split(' ')[0]
    return $expected -and (Get-FileHash -LiteralPath "$Path$Suffix" -Algorithm SHA256).Hash -eq $expected
}

function Clear-Incoming { Get-ChildItem -LiteralPath $Incoming | Remove-Item -Force }

# Fetches files in small groups, so that a connection that breaks costs little. A file counts only when it matches its checksum.
function Receive-Files([string]$From, [string[]]$Names, [string]$To) {
    for ($first = 0; $first -lt $Names.Count; $first += 5) {
        $group = @($Names[$first..([Math]::Min($first + 4, $Names.Count - 1))])
        Clear-Incoming
        $result = Invoke-Sftp @($group | ForEach-Object { "get $From/$_ $_.part"; "get $From/$_.sha256 $_.sha256.part" })
        foreach ($name in $group) {
            $file = Join-Path $Incoming $name
            if (Test-Whole $file '.part') {
                Move-Item -LiteralPath "$file.part" -Destination (Join-Path $To $name) -Force
                Move-Item -LiteralPath "$file.sha256.part" -Destination (Join-Path $To "$name.sha256") -Force
                $script:Fetched++
                if (-not $Quiet) { Write-Host "  $name" }
            } elseif ($result.Code -eq 0) { $script:Damaged += $name; Say "damaged, not kept: $name" }
        }
        if ($result.Code -ne 0) { throw (Get-Why $result.Err) }
    }
}

function Get-Here([string]$Where, [string]$Pattern) {
    @(Get-ChildItem -LiteralPath $Where -File | Where-Object { $_.Name -match $Pattern -and (Test-Path -LiteralPath "$($_.FullName).sha256") } | ForEach-Object { $_.Name })
}

function Copy-Backups {
    $list = Invoke-Sftp @('ls -1 database', 'ls -1 rebuild')
    if ($list.Code -ne 0) { throw (Get-Why $list.Err) }
    $there = @{ database = @(); rebuild = @() }
    foreach ($line in $list.Out) { if ($line -match '^/?(database|rebuild)/([\w.-]+)\s*$') { $there[$Matches[1]] += $Matches[2] } }
    $offered = @($there.database | Where-Object { $_ -match $BACKUP_NAME -and $there.database -contains "$_.sha256" })

    $here = Get-Here $Database $BACKUP_NAME
    $kept = @(Select-Kept (@($here) + @($offered) | Select-Object -Unique) (Get-Date))
    Receive-Files 'database' @($kept | Where-Object { $here -notcontains $_ }) $Database   # the newest first
    foreach ($name in $here) {
        if ($kept -notcontains $name) { Remove-Item -LiteralPath (Join-Path $Database $name), (Join-Path $Database "$name.sha256") -Force; $script:Removed++ }
    }

    $releases = @($there.rebuild | Where-Object { $_ -match $RELEASE_NAME -and $there.rebuild -contains "$_.sha256" -and -not (Test-Path -LiteralPath (Join-Path $Rebuild "$_.sha256")) })
    Receive-Files 'rebuild' $releases $Rebuild
    if ($there.rebuild -contains 'certificate.tar.sha256') {
        Clear-Incoming
        $got = Invoke-Sftp @('get rebuild/certificate.tar.sha256')
        if ($got.Code -ne 0) { throw (Get-Why $got.Err) }
        $mine = Join-Path $Rebuild 'certificate.tar.sha256'
        if (-not (Test-Path -LiteralPath $mine) -or (Get-Content -LiteralPath $mine -Raw) -ne (Get-Content -LiteralPath (Join-Path $Incoming 'certificate.tar.sha256') -Raw)) {
            Receive-Files 'rebuild' @('certificate.tar') $Rebuild
        }
    }
    Get-ChildItem -LiteralPath $Rebuild -File | Where-Object { $_.Name -match $RELEASE_NAME } | Sort-Object LastWriteTime -Descending | Select-Object -Skip $RELEASE_COUNT |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName, "$($_.FullName).sha256" -Force -ErrorAction SilentlyContinue }
    if ($script:Damaged) { throw "these files on the server do not match their checksums: $($script:Damaged -join ', ')" }   # all others are here
}

# The server cannot see whether a copy arrived whole. This login, which can do nothing else, tells it that all is here.
function Confirm-Copies {
    $told = Invoke-Sftp @('pwd') 'receipt'
    if ($told.Code -ne 0) { throw "all backups are here, but the server could not be told: $(Get-Why $told.Err)" }
}

function Copy-Patiently([int[]]$Gaps) {
    for ($try = 1; ; $try++) {
        $script:Damaged = @()
        try { Copy-Backups; Confirm-Copies; return }
        catch {
            $why = "$($_.Exception.Message)"
            if ($try -gt $Gaps.Count -or $why -match $NO_USE) { throw }
            Say "try $try did not work: $why. Again in $($Gaps[$try - 1]) seconds."
            Start-Sleep -Seconds $Gaps[$try - 1]
        } finally { Clear-Incoming }
    }
}

# Tells the person at this computer, at most once a day.
function Show-Warning($State, [string]$Newest) {
    $moment = Get-Moment $Newest
    if ($moment -and ((Get-Date) - $moment).TotalHours -lt $OLD_HOURS) { return }
    if ([int]$State['failures'] -gt 0 -and [int]$State['failures'] -lt $FAILURES) { return }   # just switched on, or a short cut of the internet
    $today = Get-Date -Format 'yyyy-MM-dd'
    if ($State['warned'] -eq $today) { return }
    $State['warned'] = $today
    Write-Json $StateFile $State
    $age = if ($moment) { "آخرین نسخهٔ پشتیبان روی این کامپیوتر $([int]((Get-Date) - $moment).TotalHours) ساعت قدیمی است." } else { 'هنوز هیچ نسخهٔ پشتیبانی روی این کامپیوتر نیست.' }
    $why = if ([int]$State['failures'] -gt 0) { 'این کامپیوتر نمی‌تواند به سرور وصل شود.' } else { 'سرور نسخهٔ تازه‌ای نساخته است.' }
    $text = "$age`n$why`n`nاگر اینترنت وصل است، پنل را در مرورگر باز کنید و موضوع را به مدیر پنل بگویید."
    Say "WARNING: the newest backup here is too old ($Newest)."
    if ($env:REBEL_NO_POPUP) { return }
    (New-Object -ComObject WScript.Shell).Popup($text, 3000, 'پشتیبان پنل', 0x30 + 0x1000 + 0x100000 + 0x80000) | Out-Null
}

function Get-TaskParts {
    $line = "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Program 'pull-backups.ps1')`" -Folder `"$Folder`" -Quiet"
    return @{
        Action = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\conhost.exe') -Argument $line
        # at fixed times, and when this person logs in: Windows cannot make up for a missed run while nobody is logged in
        Trigger = @((New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes($AT_MINUTE) -RepetitionInterval (New-TimeSpan -Hours $EVERY_HOURS)),
                    (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"))
        Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
    }
}

function Install-Task {
    $copy = Join-Path $Program 'pull-backups.ps1'
    if ($PSCommandPath -ne $copy) { Copy-Item -LiteralPath $PSCommandPath -Destination $copy -Force }
    if ($NoTask) { return }
    $parts = Get-TaskParts
    Register-ScheduledTask -TaskName $TASK_NAME -Description 'Copies the backups of the panel to this computer' -Action $parts.Action -Trigger $parts.Trigger -Settings $parts.Settings -Force | Out-Null
}

function Write-SshConfig {
    $key = $KeyFile.Replace('\', '/'); $known = (Join-Path $Program 'known_hosts').Replace('\', '/')
    $text = @("Host backups", "  User rebel-pull", "Host receipt", "  User rebel-pulled",
              "Host *", "  HostName $Address", "  Port $($Settings['port'])", "  IdentityFile `"$key`"", "  IdentitiesOnly yes",
              "  UserKnownHostsFile `"$known`"", "  StrictHostKeyChecking accept-new", "  BatchMode yes", "  ConnectTimeout 20", "  ServerAliveInterval 15", "  ServerAliveCountMax 4") -join "`n"
    [IO.File]::WriteAllText($SshConfig, $text + "`n", $UTF8)
}

function Initialize-Key {
    if (Test-Path -LiteralPath $KeyFile) { return }
    $parent = Split-Path $KeyFile
    if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
    $run = Start-Process -FilePath $Keygen -ArgumentList "-q -t ed25519 -N `"`" -C `"backups`" -f `"$KeyFile`"" -NoNewWindow -Wait -PassThru
    if ($run.ExitCode -ne 0) { throw 'the key could not be made' }
}

function Show-HowToAllow {
    Write-Host ''
    Write-Host "THE SERVER DOES NOT KNOW THIS COMPUTER YET. Its key (this file may be given to anybody):"
    Write-Host "  $KeyFile.pub"
    Write-Host "Somebody who can log in to the server allows it, with a name for this computer (no spaces). On this computer, or after sending them the file:"
    Write-Host "  scp `"$KeyFile.pub`" rebel:backup.pub"
    Write-Host "  ssh -t rebel sudo rebel-ssh add-backup-key backup.pub owner-pc"
    Write-Host "Then run pull-backups.cmd again, or wait: it tries again by itself."
}

function Send-ForRebuild {
    $newest = @(Get-Here $Database $BACKUP_NAME | Sort-Object)[-1]
    $release = Get-ChildItem -LiteralPath $Rebuild -File | Where-Object { $_.Name -match $RELEASE_NAME } | Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $newest -or -not $release) { throw 'there is no backup, or no release, on this computer' }
    $files = @((Join-Path $Database $newest), $release.FullName)
    $certificate = Join-Path $Rebuild 'certificate.tar'
    if (Test-Path -LiteralPath $certificate) { $files += $certificate }
    foreach ($file in $files) { if (-not (Test-Whole $file)) { throw "$file is damaged" } }
    Write-Host "Sending $newest, $($release.Name)$(if ($files.Count -gt 2) { ' and the certificate' }) to $SendTo ..."
    # quoted for Start-Process; scp asks for the password itself
    $arguments = "-o StrictHostKeyChecking=accept-new " + (@($files | ForEach-Object { "`"$_`" `"$_.sha256`"" }) -join ' ') + " ${SendTo}:"
    $run = Start-Process -FilePath $Scp -ArgumentList $arguments -NoNewWindow -Wait -PassThru
    if ($run.ExitCode -ne 0) { throw 'the files were not sent' }
    Write-Host ''
    Write-Host "Sent. Now on the server (ssh $SendTo):"
    Write-Host "  mkdir -p release && tar -xf $($release.Name) -C release --strip-components=1"
    Write-Host "  sudo bash release/rebuild.sh ."
}

function Show-Status {
    $names = @(Get-Here $Database $BACKUP_NAME | Sort-Object); $state = Read-Json $StateFile
    $newest = if ($names) { $names[-1] } else { 'none' }
    Write-Host "Folder     : $Folder"
    Write-Host "Backups    : $($names.Count), newest $newest$(if ($names) { ' (oldest ' + $names[0] + ')' })"
    Write-Host "Last copy  : $(if ($state['success']) { $state['success'] } else { 'never' })$(if ([int]$state['failures'] -gt 0) { ', since then ' + $state['failures'] + ' tries failed: ' + $state['why'] })"
    Write-Host "For rebuild: $(@(Get-ChildItem -LiteralPath $Rebuild -File | Where-Object { $_.Name -notlike '*.sha256' } | ForEach-Object { $_.Name }) -join ', ')"
    $task = Get-ScheduledTask -TaskName $TASK_NAME -ErrorAction SilentlyContinue
    $next = if ($task) { ($task | Get-ScheduledTaskInfo).NextRunTime }
    Write-Host "By itself  : $(if ($task) { "every $EVERY_HOURS hours$(if ($next) { ', next ' + $next.ToString('yyyy-MM-dd HH:mm') })" } else { 'NO - run pull-backups.cmd once more' })"
    Write-Host "Log        : $LogFile"
}

if ($MyInvocation.InvocationName -eq '.') { return }   # the tests load the functions

# ---------------------------------------------------------------------------------------------------------------- start

if (-not $Folder) { $Folder = Join-Path $env:USERPROFILE 'rebel-backups' }
$Folder = [IO.Path]::GetFullPath($Folder)
$Database = Join-Path $Folder 'database'; $Rebuild = Join-Path $Folder 'rebuild'; $Program = Join-Path $Folder 'program'; $Incoming = Join-Path $Program 'incoming'
$SettingsFile = Join-Path $Program 'settings.json'; $StateFile = Join-Path $Program 'state.json'; $LogFile = Join-Path $Folder 'log.txt'; $SshConfig = Join-Path $Program 'ssh_config'
$script:Fetched = 0; $script:Removed = 0; $script:Damaged = @(); $lock = $null
try {
    if (-not $SshFolder) { $SshFolder = Join-Path $env:USERPROFILE '.ssh' }
    $KeyFile = Join-Path $SshFolder 'rebel_backup'
    $OpenSsh = Join-Path $env:SystemRoot 'System32\OpenSSH'
    if (-not (Test-Path (Join-Path $OpenSsh 'sftp.exe'))) { throw 'Windows has no OpenSSH here: Settings, Apps, Optional features, add "OpenSSH Client".' }
    $Sftp = Join-Path $OpenSsh 'sftp.exe'; $Scp = Join-Path $OpenSsh 'scp.exe'; $Keygen = Join-Path $OpenSsh 'ssh-keygen.exe'

    if ($Uninstall) {
        if (Get-ScheduledTask -TaskName $TASK_NAME -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $TASK_NAME -Confirm:$false }
        Write-Host "It no longer runs by itself. The copies stay in $Folder."
        Write-Host "So that this computer may no longer read the backups either: ssh -t rebel sudo rebel-ssh remove-backup-key NAME"; exit 0
    }
    foreach ($path in $Database, $Rebuild, $Program, $Incoming) { if (-not (Test-Path -LiteralPath $path)) { New-Item -ItemType Directory -Path $path | Out-Null } }
    $Settings = Read-Json $SettingsFile
    if ($Status) { Show-Status; exit 0 }

    if ($Server) {   # only when it is another one than the panel's own, for example a bare IP; remembered
        if ($Server -notmatch '^[A-Za-z0-9.-]+$') { throw 'that is not an address' }
        $Settings['server'] = $(if ($Server -eq $DOMAIN) { '' } else { $Server })
    }
    $Address = if ($Settings['server']) { $Settings['server'] } else { $DOMAIN }
    if ($Port) { $Settings['port'] = $Port } elseif (-not $Settings['port']) { $Settings['port'] = 22 }
    Write-Json $SettingsFile $Settings
    if ($SendTo) { Send-ForRebuild; exit 0 }

    try { $lock = [IO.File]::Open((Join-Path $Program 'running.lock'), 'OpenOrCreate', 'ReadWrite', 'None') }
    catch { if (-not $Quiet) { Write-Host 'It is already running. Try again in a minute.' }; exit 1 }
    if (Test-Path -LiteralPath $LogFile) { $lines = @(Get-Content -LiteralPath $LogFile -Encoding UTF8); if ($lines.Count -gt $LOG_LINES) { Set-Content -LiteralPath $LogFile -Value $lines[(-$LOG_LINES + 50)..-1] -Encoding UTF8 } }
    Initialize-Key
    Write-SshConfig
    if ($NewServer) { Remove-Item -LiteralPath (Join-Path $Program 'known_hosts') -ErrorAction SilentlyContinue }

    $state = Read-Json $StateFile; $code = 0
    if (-not $Quiet) { Write-Host "Copying the backups of $Address to $Folder ..." }
    try {
        Copy-Patiently $(if ($Quiet) { $PATIENT } else { $IN_A_HURRY })
        $state['success'] = Get-Date -Format 'yyyy-MM-dd HH:mm'; $state['failures'] = 0; $state['why'] = ''
        $all = @(Get-Here $Database $BACKUP_NAME | Sort-Object)
        Say "OK: $(if ($script:Fetched) { "$($script:Fetched) new" } else { 'nothing new' }), $($all.Count) backups here, newest $(if ($all) { $all[-1] } else { 'none' })$(if ($script:Removed) { ", $($script:Removed) older ones deleted" })"
    } catch {
        $code = 1; $state['failures'] = [int]$state['failures'] + 1; $state['why'] = "$($_.Exception.Message)"
        Say "NOT DONE: $($state['why'])"
    }
    Write-Json $StateFile $state
    if (-not $Quiet) {   # also when the server does not know this computer yet: once it does, all goes on by itself
        Install-Task
        Write-Host ''; Show-Status
        if ("$($state['why'])" -match '^the server does not know the key') { Show-HowToAllow }
    }
    $lock.Close(); $lock = $null
    if ($Quiet) { Show-Warning $state ([string](@(Get-Here $Database $BACKUP_NAME | Sort-Object)[-1])) }
    exit $code
} catch {
    Write-Host "It could not run: $($_.Exception.Message)"
    if (Test-Path -LiteralPath $Program) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $($_.Exception.Message)" -Encoding UTF8 }
    exit 2
} finally {
    if ($lock) { $lock.Close() }
}
