@echo off
rem Move day, on the old shop laptop (docs\RUNNING-server.md, section 15). This one file is all it needs: it is sent there and double-clicked.
rem It makes a last checked backup, puts it with its checksum into a folder on the desktop, and closes the old app. Nothing is installed.
rem   close-old-laptop.cmd --undo        the old app can be opened again (section 16). A second double-click offers the same
rem   --folder PATH                      the folder of the app, when it is not found by itself
rem   --updated                          also on a laptop that has the new version (it refuses there, because that may be the wrong computer)
rem   --console, --yes, --desktop PATH   for the tests: no window, no question, another desktop
rem Exit codes: 0 done, 1 refused or cancelled, 2 something failed. The steps are also in data\logs\close-old-laptop.log
setlocal
set "REBEL_SELF=%~f0"
set "REBEL_ARGS=%*"
echo Please wait. The messages come in a window of their own. Do not close this one.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -STA -Command "$t = [IO.File]::ReadAllText($env:REBEL_SELF, [Text.Encoding]::UTF8); & ([scriptblock]::Create($t.Substring($t.LastIndexOf('#:POWERSHELL:#'))))"
exit /b %ERRORLEVEL%
#:POWERSHELL:#
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2

$DOMAIN = 'rebelify.ir'                    # written here by tools/server/domain.py; the setting is in frontend/branding/brand.json
$PANEL = "https://$DOMAIN"
$CLOSED = 'REBEL-MOVED-TO-SERVER'          # stands in the files that replace the start files
$KEPT = '.before-move'                     # the original beside each of them
$START_FILES = 'update-rebel.cmd', 'start-rebel.cmd'
$FRESH_MINUTES = 5
$ASCII = [Text.Encoding]::ASCII
$TITLE = 'انتقال به پنل'

# ------------------------------------------------------------------ options, window, log

$option = @{}
$words = @([regex]::Matches([string]$env:REBEL_ARGS, '"([^"]*)"|(\S+)') | ForEach-Object { if ($_.Groups[1].Success) { $_.Groups[1].Value } else { $_.Groups[2].Value } })
for ($i = 0; $i -lt $words.Count; $i++) {
    switch ($words[$i]) {
        { $_ -in '--undo', '--updated', '--console', '--yes' } { $option[$_] = $true }
        { $_ -in '--folder', '--desktop' } { $i++; if ($i -ge $words.Count) { Write-Host "$_ needs a path"; exit 2 }; $option[$_] = $words[$i] }
        default { Write-Host "unknown option: $_"; exit 2 }
    }
}
$console = $option.ContainsKey('--console')
$script:log = $null; $script:busy = $false; $script:form = $null; $script:box = $null
$desktop = if ($option.ContainsKey('--desktop')) { $option['--desktop'] } else { [Environment]::GetFolderPath('Desktop') }

if ($console) { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false }
else {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    [Windows.Forms.Application]::EnableVisualStyles()
    $script:form = New-Object Windows.Forms.Form -Property @{ Text = $TITLE; Width = 720; Height = 470; StartPosition = 'CenterScreen'; RightToLeft = 'Yes'; RightToLeftLayout = $true; MaximizeBox = $false }
    $script:box = New-Object Windows.Forms.TextBox -Property @{ Multiline = $true; ReadOnly = $true; ScrollBars = 'Vertical'; Dock = 'Fill'; BackColor = 'White'; Font = (New-Object Drawing.Font 'Tahoma', 11); TabStop = $false }
    $script:form.Controls.Add($script:box)
    $script:form.Add_FormClosing({ if ($script:busy) { $_.Cancel = $true } })
    $script:form.Show(); $script:form.Activate()
}

function Write-Log([string]$Text) {
    if ($script:log) { try { [IO.File]::AppendAllText($script:log, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Text`r`n", [Text.Encoding]::UTF8) } catch { } }
}

function Say([string]$Text) {
    Write-Log $Text
    if ($console) { Write-Host $Text; return }
    $script:box.AppendText($Text.Replace("`r", '').Replace("`n", "`r`n") + "`r`n`r`n")
    [Windows.Forms.Application]::DoEvents()
}

# Not Windows' own message box: its buttons speak the language of Windows, and the texts here say «بله». True for the first button.
function Show-Box([string]$Text, [string[]]$Buttons) {
    $dialog = New-Object Windows.Forms.Form -Property @{ Text = $TITLE; StartPosition = 'CenterParent'; FormBorderStyle = 'FixedDialog'; MaximizeBox = $false; MinimizeBox = $false
        RightToLeft = 'Yes'; RightToLeftLayout = $true; AutoSize = $true; AutoSizeMode = 'GrowAndShrink'; Font = $script:box.Font }
    $rows = New-Object Windows.Forms.FlowLayoutPanel -Property @{ FlowDirection = 'TopDown'; WrapContents = $false; AutoSize = $true; Padding = 16 }
    $rows.Controls.Add((New-Object Windows.Forms.Label -Property @{ Text = $Text; AutoSize = $true; MaximumSize = (New-Object Drawing.Size 560, 0); Margin = 8 }))
    $line = New-Object Windows.Forms.FlowLayoutPanel -Property @{ AutoSize = $true; Margin = 8 }
    foreach ($name in $Buttons) {
        $button = New-Object Windows.Forms.Button -Property @{ Text = $name; AutoSize = $true; MinimumSize = (New-Object Drawing.Size 110, 36); DialogResult = $(if ($name -eq $Buttons[0]) { 'Yes' } else { 'No' }) }
        $line.Controls.Add($button)
    }
    $rows.Controls.Add($line); $dialog.Controls.Add($rows)
    $dialog.ActiveControl = $button; $dialog.CancelButton = $button   # Enter, Escape and the cross mean the last one: «خیر»
    return $dialog.ShowDialog($script:form) -eq 'Yes'
}

function Confirm-Step([string]$Text) {
    if ($console) { Write-Host $Text; return $option.ContainsKey('--yes') }
    return Show-Box $Text 'بله', 'خیر'
}

# A refusal or failure that has its own Persian words. Anything else that is thrown is a surprise, and is told as one.
function Stop-Here([string]$Text) { throw (New-Object InvalidOperationException $Text) }

# Runs the app's own Python. The app that it starts lives on, so this waits for the command alone and not for what it leaves behind.
function Invoke-Python([string]$Arguments, [int]$Seconds) {
    $info = New-Object Diagnostics.ProcessStartInfo -Property @{
        FileName = (Join-Path $root '.venv\Scripts\python.exe'); Arguments = $Arguments; WorkingDirectory = $root; UseShellExecute = $false; CreateNoWindow = $true
        RedirectStandardOutput = $true; RedirectStandardError = $true; StandardOutputEncoding = [Text.Encoding]::UTF8; StandardErrorEncoding = [Text.Encoding]::UTF8
    }
    $info.EnvironmentVariables['PYTHONUTF8'] = '1'
    $info.EnvironmentVariables.Remove('REBEL_DB')   # always the shop's own database, never a practice copy
    $run = [Diagnostics.Process]::Start($info)
    $out = $run.StandardOutput.ReadToEndAsync(); $err = $run.StandardError.ReadToEndAsync()
    $until = (Get-Date).AddSeconds($Seconds)
    while (-not $run.WaitForExit(100)) {
        if (-not $console) { [Windows.Forms.Application]::DoEvents() }
        if ((Get-Date) -gt $until) { try { $run.Kill() } catch { }; Write-Log "$Arguments : no end after $Seconds s"; return @{ Code = 124; Text = '' } }
    }
    $text = ''
    foreach ($part in $out, $err) { if ($part.Wait(3000)) { $text += $part.Result } }
    Write-Log "$Arguments : exit $($run.ExitCode)`r`n$text"
    return @{ Code = $run.ExitCode; Text = $text }
}

# ------------------------------------------------------------------ the folder of the app

function Test-App([string]$Path) {
    if (-not $Path) { return $false }
    foreach ($part in 'start-rebel.cmd', 'data\shop.db', '.venv\Scripts\python.exe', 'tools\run_app\__main__.py') {
        if (-not (Test-Path -LiteralPath (Join-Path $Path $part) -PathType Leaf)) { return $false }
    }
    return $true
}

function Find-App {
    if ($option.ContainsKey('--folder')) { if (Test-App $option['--folder']) { return (Resolve-Path -LiteralPath $option['--folder']).ProviderPath } else { Stop-Here "برنامه در این پوشه نیست:`n$($option['--folder'])" } }
    $here = Split-Path -Parent $env:REBEL_SELF
    if (Test-App $here) { return $here }
    $places = @(Join-Path $env:USERPROFILE 'rebel-store-manager')
    try {   # where the shortcut on the desktop leads
        $shell = New-Object -ComObject Shell.Application
        foreach ($item in @($shell.NameSpace($desktop).Items())) {
            if ($item.IsLink) { $target = $item.GetLink.Path; if ($target -like '*\start-rebel.cmd') { $places += Split-Path -Parent $target } }
        }
    } catch { }
    $found = @($places | Where-Object { Test-App $_ } | ForEach-Object { (Resolve-Path -LiteralPath $_).ProviderPath.TrimEnd('\') } | Sort-Object -Unique)
    if ($found.Count -eq 1) { return $found[0] }
    Stop-Here "پوشهٔ برنامه پیدا نشد.`nاین فایل را داخل پوشهٔ برنامه بگذارید (کنار فایل start-rebel) و دوباره روی آن دوبار کلیک کنید."
}

# ------------------------------------------------------------------ closing and opening the old app

function Test-Closed([string]$Name) {
    $path = Join-Path $root $Name
    return (Test-Path -LiteralPath $path) -and [IO.File]::ReadAllText($path).Contains($CLOSED)
}

function Get-ClosedFile {
    $text = "برنامهٔ این لپ‌تاپ بسته شده است و اطلاعات آن قدیمی است.`n`nاز این به بعد در مرورگر کار کنید:`n$PANEL`n`nاگر پنل باز نمی‌شود، به مدیر خبر بدهید. اینجا چیزی وارد نکنید."
    $code = "`$t = '$text'; if (`$env:REBEL_NO_WINDOW) { [Console]::OutputEncoding = New-Object Text.UTF8Encoding `$false; Write-Host `$t } else { Add-Type -AssemblyName System.Windows.Forms; " +
            "[void][Windows.Forms.MessageBox]::Show(`$t, '$TITLE', 'OK', 'Information', 'Button1', 'RightAlign, RtlReading') }"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($code))
    return (@('@echo off', "rem $CLOSED. The original of this file is beside it (*$KEPT). close-old-laptop.cmd --undo puts it back.",
              "echo THIS APP IS CLOSED. The data is on the server now: $PANEL",
              "`"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`" -NoProfile -STA -EncodedCommand $encoded", 'exit /b 1') -join "`r`n") + "`r`n"
}

function Open-OldApp {
    foreach ($name in $START_FILES) {
        $path = Join-Path $root $name
        if ((Test-Closed $name) -and -not (Test-Path -LiteralPath "$path$KEPT")) { Stop-Here "اصل فایل $name پیدا نشد. به مدیر خبر بدهید." }
    }
    foreach ($name in $START_FILES) {
        $path = Join-Path $root $name
        if (Test-Closed $name) { Move-Item -LiteralPath "$path$KEPT" -Destination $path -Force }
        elseif (Test-Path -LiteralPath "$path$KEPT") { Remove-Item -LiteralPath "$path$KEPT" }   # stopped between the copy and the change
    }
    if (Test-Path -LiteralPath $mark) { Remove-Item -LiteralPath $mark }
}

function Close-OldApp([string]$Backup) {
    try {
        # A newer version of the app looks at the mark below by itself, and its updater wants its files as they are.
        foreach ($name in @($START_FILES | Where-Object { -not $newer })) {
            $path = Join-Path $root $name
            if (-not (Test-Path -LiteralPath $path) -or (Test-Closed $name)) { continue }
            Copy-Item -LiteralPath $path -Destination "$path$KEPT" -Force
            [IO.File]::WriteAllText($path, (Get-ClosedFile), $ASCII)
        }
        [IO.File]::WriteAllText($mark, (@{ state = 'done'; at = (Get-Date -Format 'yyyy-MM-dd HH:mm'); host = 'rebel'; backup = $Backup } | ConvertTo-Json), $ASCII)
    } catch {
        Write-Log "closing failed: $_"
        Open-OldApp
        Stop-Here "فایل‌های شروع برنامه عوض نشدند.`nبه مدیر خبر بدهید."
    }
}

# ------------------------------------------------------------------ the last backup

function Get-Sha([string]$Path) { return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }

function Get-LastBackup {
    Say '۱ از ۵: برنامه باز می‌شود، اگر بسته باشد. ممکن است یک دقیقه طول بکشد …'
    if ((Invoke-Python '-m tools.run_app --no-browser' 600).Code -ne 0) { Stop-Here 'برنامه باز نشد، پس پشتیبان تازه ساخته نشد.' }
    Say '۲ از ۵: آخرین پشتیبان ساخته می‌شود و برنامه بسته می‌شود …'
    $stop = Invoke-Python '-m tools.run_app --stop' 120
    if ($stop.Code -ne 0) { Stop-Here "برنامه بسته نشد.`nلپ‌تاپ را یک بار خاموش و روشن کنید و دوباره روی این فایل دوبار کلیک کنید." }
    $newest = Get-ChildItem -LiteralPath (Join-Path $root 'data\backups') -Filter 'daily-*.db' -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^daily-\d{4}-\d{2}-\d{2}-\d{6}(-\d+)?\.db$' } | Sort-Object LastWriteTime | Select-Object -Last 1
    $age = if ($newest) { [math]::Abs(((Get-Date) - $newest.LastWriteTime).TotalMinutes) } else { [double]::MaxValue }
    # The backup made when the app starts may be fresh as well, but only the one of this stop has everything in it.
    if ($age -gt $FRESH_MINUTES -or -not $stop.Text.Contains("Backup before stopping: $($newest.Name) saved")) {
        Stop-Here 'پشتیبان تازه ساخته نشد. پشتیبان‌های قدیمی فرستاده نمی‌شوند، چون آخرین سفارش‌ها در آن‌ها نیست.'
    }
    $until = (Get-Date).AddSeconds(10)
    while ($true) {
        try { [IO.File]::Open((Join-Path $root 'data\shop.db'), 'Open', 'Read', 'None').Dispose(); break }
        catch { if ((Get-Date) -gt $until) { Stop-Here "یک برنامهٔ دیگر هنوز از اطلاعات فروشگاه استفاده می‌کند.`nلپ‌تاپ را یک بار خاموش و روشن کنید و دوباره روی این فایل دوبار کلیک کنید." }; Start-Sleep -Milliseconds 500 }
    }
    return $newest
}

function Save-Backup($Backup) {
    Say '۳ از ۵: پشتیبان بررسی می‌شود …'
    if ((Invoke-Python "-m tools.integrity_check --db `"$($Backup.FullName)`"" 300).Code -ne 0) {
        Stop-Here "بررسی پشتیبان یک مشکل پیدا کرد. این فایل را برای مدیر بفرستید:`n$($script:log)"
    }
    Say '۴ از ۵: پشتیبان روی دسکتاپ کپی می‌شود …'
    $folder = Join-Path $desktop "rebel-move-$(Get-Date -Format 'yyyy-MM-dd-HHmmss')"
    try {
        [void](New-Item -ItemType Directory -Path "$folder-unfinished")
        $sha = Get-Sha $Backup.FullName
        $copy = Join-Path "$folder-unfinished" $Backup.Name
        Copy-Item -LiteralPath $Backup.FullName -Destination $copy
        if ((Get-Sha $copy) -ne $sha) { throw 'the copy is not the same' }
        [IO.File]::WriteAllText("$copy.sha256", "$sha  $($Backup.Name)`n", $ASCII)
        Rename-Item -LiteralPath "$folder-unfinished" -NewName (Split-Path -Leaf $folder)
    } catch {
        Write-Log "the folder on the desktop: $_"
        Remove-Item -LiteralPath "$folder-unfinished" -Recurse -Force -ErrorAction SilentlyContinue
        Stop-Here 'پشتیبان روی دسکتاپ کپی نشد. شاید دیسک پر است.'
    }
    return $folder
}

# ------------------------------------------------------------------ what happens

$code = 0; $root = $null; $mark = $null; $newer = $false; $touched = $false
try {
    $script:busy = $true
    $root = Find-App
    $mark = Join-Path $root 'data\moved-to-server.json'
    [void](New-Item -ItemType Directory -Force -Path (Join-Path $root 'data\logs'))
    $script:log = Join-Path $root 'data\logs\close-old-laptop.log'
    Say "پوشهٔ برنامه:`n$root"
    $newer = Test-Path -LiteralPath (Join-Path $root 'move-to-server.cmd')
    if ($newer -and -not $option.ContainsKey('--updated') -and -not $option.ContainsKey('--undo')) {
        Stop-Here "این فایل برای لپ‌تاپ قدیمی فروشگاه است، ولی برنامهٔ این کامپیوتر نسخهٔ جدید است.`nمطمئن شوید که روی کامپیوتر درست هستید و به مدیر خبر بدهید."
    }
    $isClosed = (Test-Path -LiteralPath $mark) -or @($START_FILES | Where-Object { Test-Closed $_ }).Count -gt 0
    if ($option.ContainsKey('--undo') -or $isClosed) {
        if (-not $isClosed) { Say 'برنامهٔ این لپ‌تاپ بسته نشده است. کاری لازم نیست.' }
        elseif (Confirm-Step "برنامهٔ این لپ‌تاپ بسته شده است.`n`nمی‌خواهید دوباره باز شود؟`nفقط اگر مدیر گفته است «بله» را بزنید: هرچه در پنل وارد شده، اینجا نیست.") {
            Open-OldApp
            Say "انجام شد. برنامهٔ قدیمی مثل قبل با start-rebel باز می‌شود."
        }
        else { Say 'چیزی عوض نشد. برنامهٔ این لپ‌تاپ بسته مانده است.'; $code = 1 }
    }
    elseif (Confirm-Step "این کار آخرین پشتیبان را می‌سازد و بعد برنامهٔ قدیمی را روی این لپ‌تاپ می‌بندد.`n`nقبل از ادامه:`n- هرچه نیمه‌کاره است ذخیره کنید.`n- صفحه‌های برنامه را در مرورگر ببندید.`n- هیچ‌کس دیگر چیزی وارد نکند.`n`nادامه می‌دهید؟") {
        $touched = $true
        $backup = Get-LastBackup
        $folder = Save-Backup $backup
        Say '۵ از ۵: برنامهٔ قدیمی بسته می‌شود …'
        Close-OldApp $backup.Name
        Say "تمام شد.`n`nاین پوشه روی دسکتاپ است:`n$(Split-Path -Leaf $folder)`n`nهر دو فایل داخل آن را برای مدیر بفرستید (با بله یا فلش) و اسم فایل‌ها را عوض نکنید.`nتا مدیر خبر نداده، سفارش‌ها را روی کاغذ بنویسید. بعد از آن فقط در پنل کار کنید:`n$PANEL"
        if (-not $console) { Start-Process explorer.exe "`"$folder`"" }
    }
    else { Say 'لغو شد. چیزی عوض نشد.'; $code = 1 }
} catch {
    $known = $_.Exception -is [InvalidOperationException] -and $_.Exception.GetType() -eq [InvalidOperationException]
    $code = if ($known) { 1 } else { 2 }
    Write-Log "exit $code : $_ $($_.ScriptStackTrace)"
    $text = if ($known) { $_.Exception.Message } else { "یک خطای پیش‌بینی‌نشده پیش آمد:`n$($_.Exception.Message)`nاز این صفحه عکس بگیرید و برای مدیر بفرستید." }
    if ($touched) { $text += "`n`nلپ‌تاپ بسته نشده و اطلاعات فروشگاه دست نخورده است. برنامه مثل قبل با start-rebel باز می‌شود." }
    Say "انجام نشد.`n$text"
    if (-not $console) { [void](Show-Box "انجام نشد.`n`n$text" 'باشه') }
} finally { $script:busy = $false }
if (-not $console) {
    Say 'این پنجره را می‌توانید ببندید.'
    while ($script:form.Visible) { [Windows.Forms.Application]::DoEvents(); Start-Sleep -Milliseconds 50 }
}
exit $code
