# Install Afterword for the signed-in person without asking anything, so an IT tool such as Intune,
# Group Policy or PDQ Deploy can put it on many computers (docs/IT-INSTALL.md).
#
#     scripts\silent_install.cmd               install, update an older copy, or repair this one
#     scripts\silent_install.cmd -Uninstall    remove the app; recordings, transcripts and settings are kept
#
# Options: -Destination <folder> (default %LOCALAPPDATA%\Programs\Afterword), -Log <file> (default
# %LOCALAPPDATA%\Afterword\install.log), -NoShortcuts (no desktop or Start menu shortcut, and Afterword is not
# switched on to start at login until it is first opened; for testing, or when another tool makes them).
#
# Run it from an unzipped Afterword-<version> folder, as the person who will use Afterword: it installs
# into that person's own folders, so Install update from file keeps working as it does after scripts\install.bat.
# It copies the folder's files (the list in .afterword-files) to the destination, then runs the steps of
# scripts\install.bat: uv, Python and the libraries, the speech models, Afterword.exe and the shortcuts.
# Run again, it finishes what a cut-short run left, or updates an older copy. It never replaces a newer one.
#
# Exit codes: 0 done; 1618 Afterword is open on this computer, so nothing was changed (try again later; Intune
# does by default); 1 failed (the log says why).

[CmdletBinding()]
param(
    [switch]$Uninstall,
    [string]$Destination = (Join-Path $env:LOCALAPPDATA "Programs\Afterword"),
    [string]$Log = (Join-Path $env:LOCALAPPDATA "Afterword\install.log"),
    [switch]$NoShortcuts,
    # The entry in the person's list of installed apps. Another key only for testing.
    [string]$UninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Afterword"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$UvVersion = "0.13.10"  # the uv Afterword is tested with: keep in step with scripts\install.bat and pyproject.toml
# The SHA-256 of uv-x86_64-pc-windows-msvc.zip for $UvVersion, from that release's page on GitHub
# (https://github.com/astral-sh/uv/releases). While it is empty, uv comes from astral.sh's installer
# instead, whose download is not checked against a checksum here. Change it with $UvVersion.
$UvSha256 = "297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683"  # checked 15 Dec 2026 against GitHub's digest and uv's own .sha256 file
$AppOpen = 1618  # Windows Installer's "another installation is in progress": IT tools try again later
$StartupApproved = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"
$Source = Split-Path $PSScriptRoot -Parent
$LeftAlone = @(".venv", ".git", ".update-new", ".update-old", ".update-names", ".update-running")  # as app\update_runner.py

function Write-Log([string]$Text) {
    $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $Text
    [Console]::WriteLine($line)
    try { Add-Content -LiteralPath $Log -Value $line -Encoding UTF8 } catch { }
}

function Stop-Install([string]$Message, [int]$Code = 1) {
    Write-Log $Message
    exit $Code
}

function Get-Version([string]$Folder) {
    $project = Join-Path $Folder "pyproject.toml"
    if (-not (Test-Path -LiteralPath $project)) { return $null }
    $found = Select-String -LiteralPath $project -Pattern '^version = "([0-9.]+)"' | Select-Object -First 1
    if ($found) { return [version]$found.Matches[0].Groups[1].Value }
    return $null
}

function Test-Name([string]$Name) {
    # A file of the app's own, as app\update_runner.py's managed(): a relative path with forward slashes.
    if (-not $Name -or $Name.Contains("\") -or $Name.Contains(":") -or $Name.StartsWith("/")) { return $false }
    $parts = $Name.Split("/")
    if ($parts | Where-Object { $_ -in @("", ".", "..") }) { return $false }
    return $LeftAlone -notcontains $parts[0]
}

function Read-FileList([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return @() }
    return @(Get-Content -LiteralPath $Path -Encoding UTF8 | ForEach-Object { $_.Trim() } | Where-Object { Test-Name $_ })
}

function Get-OpenAfterword {
    # Afterword, its processing or its Python, started from the destination by anyone on this computer.
    $prefix = (Join-Path $Destination "").ToLowerInvariant()
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.ToLowerInvariant().StartsWith($prefix)
    })
}

function Format-Argument([string]$Value) {
    if ($Value -notmatch '[\s"]') { return $Value }
    return '"' + ($Value -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

function Invoke-Step([string]$Title, [string]$Program, [string[]]$Arguments, [bool]$Required = $true) {
    # Run one program in the destination, its output going to the log. Windows PowerShell 5.1 would turn
    # a program's error output into errors here, so the program runs through .NET instead.
    Write-Log "$Title"
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Program
    $info.Arguments = ($Arguments | ForEach-Object { Format-Argument $_ }) -join " "
    $info.WorkingDirectory = $Destination
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.EnvironmentVariables["PYTHONUTF8"] = "1"
    $info.EnvironmentVariables["UV_NO_MODIFY_PATH"] = "1"
    foreach ($name in "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV") { $info.EnvironmentVariables.Remove($name) }
    try {
        $process = [System.Diagnostics.Process]::Start($info)
    } catch {
        if ($Required) { throw "$Title could not start: $($_.Exception.Message)" }
        Write-Log "  could not start: $($_.Exception.Message)"
        return
    }
    $errors = $process.StandardError.ReadToEndAsync()
    while (-not $process.StandardOutput.EndOfStream) { Write-Log ("  " + $process.StandardOutput.ReadLine()) }
    $process.WaitForExit()
    foreach ($line in ($errors.Result -split "\r?\n")) { if ($line.Trim()) { Write-Log "  $line" } }
    if ($process.ExitCode -ne 0) {
        if ($Required) { throw "$Title did not finish (exit code $($process.ExitCode))." }
        Write-Log "  (exit code $($process.ExitCode); setup carries on without it)"
    }
}

function Find-Uv {
    # As app\updates.py's find_uv(), so Install update from file later finds the same uv.
    $onPath = Get-Command uv -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }
    $installed = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path -LiteralPath $installed) { return $installed }
    return $null
}

function Install-CheckedUv {
    # uv's own zip from GitHub, checked against $UvSha256 before anything in it runs, then put where
    # astral.sh's installer puts uv, so Find-Uv and Install update from file find it the same way.
    $name = "uv-x86_64-pc-windows-msvc.zip"
    $work = Join-Path $env:TEMP ("afterword-uv-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        $zip = Join-Path $work $name
        Write-Log "Downloading uv $UvVersion from GitHub"
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri "https://github.com/astral-sh/uv/releases/download/$UvVersion/$name" -OutFile $zip -UseBasicParsing
        $found = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
        if ($found -ne $UvSha256) { throw "The uv download did not match its checksum ($found), so it was not used." }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $unpacked = Join-Path $work "uv"
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $unpacked)
        $programs = @(Get-ChildItem -LiteralPath $unpacked -Recurse -Filter "*.exe")
        if (-not ($programs | Where-Object { $_.Name -eq "uv.exe" })) { throw "The uv download has no uv.exe in it." }
        $bin = Join-Path $env:USERPROFILE ".local\bin"
        New-Item -ItemType Directory -Force -Path $bin | Out-Null
        foreach ($program in $programs) { Copy-Item -LiteralPath $program.FullName -Destination (Join-Path $bin $program.Name) -Force }
        Write-Log "uv $UvVersion is in $bin"
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Remove-Folder([string]$Path) {
    # The Qt library's paths are too long for Windows PowerShell 5.1's Remove-Item, so cmd removes it.
    if (Test-Path -LiteralPath $Path) {
        cmd /c rd /s /q "\\?\$Path" | Out-Null
        if (Test-Path -LiteralPath $Path) { throw "$Path could not be removed completely: a file in it may be open." }
    }
}

function Remove-OwnShortcut([string]$Path) {
    # Only a shortcut that starts this copy: one to another copy of Afterword is left alone.
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    $target = (New-Object -ComObject WScript.Shell).CreateShortcut($Path).TargetPath
    $prefix = (Join-Path $Destination "").ToLowerInvariant()
    if ($target -and $target.ToLowerInvariant().StartsWith($prefix)) {
        Remove-Item -LiteralPath $Path -Force
        Write-Log "Removed the shortcut $Path"
        return $true
    }
    return $false
}

New-Item -ItemType Directory -Force -Path (Split-Path $Log -Parent) | Out-Null
$Destination = [IO.Path]::GetFullPath($Destination).TrimEnd("\")

try {
    if ([Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
        Stop-Install ("This installs Afterword for one person, so it must run as that person, not as SYSTEM. " +
            "In Intune, set the app's install behaviour to User.")
    }

    if ($Uninstall) {
        Write-Log "Removing Afterword from $Destination"
        if (Get-OpenAfterword) { Stop-Install "Afterword is open on this computer, so nothing was removed. Try again when it is closed." $AppOpen }
        Set-Location $env:TEMP  # not inside the folder being removed
        $startup = Join-Path ([Environment]::GetFolderPath("Startup")) "Afterword.lnk"
        if (Remove-OwnShortcut $startup) {
            Remove-ItemProperty -Path $StartupApproved -Name "Afterword.lnk" -ErrorAction SilentlyContinue
        }
        foreach ($folder in "Desktop", "Programs") {
            Remove-OwnShortcut (Join-Path ([Environment]::GetFolderPath($folder)) "Afterword.lnk") | Out-Null
        }
        $registered = Get-ItemProperty -Path $UninstallKey -ErrorAction SilentlyContinue
        if ($registered -and $registered.InstallLocation -eq $Destination) { Remove-Item -Path $UninstallKey -Force }
        $prefix = (Join-Path $Destination "").ToLowerInvariant()
        if ((Join-Path $PSScriptRoot "").ToLowerInvariant().StartsWith($prefix)) {
            # Started from the copy being removed, as the installed apps list does: cmd is still reading this
            # copy's silent_install.cmd, so that one file goes a few seconds after this ends, with the folder.
            Get-ChildItem -LiteralPath $Destination -Force | Where-Object { $_.Name -ne "scripts" } | ForEach-Object {
                if ($_.PSIsContainer) { Remove-Folder $_.FullName } else { Remove-Item -LiteralPath $_.FullName -Force }
            }
            Get-ChildItem -LiteralPath (Join-Path $Destination "scripts") -Force |
                Where-Object { $_.Name -ne "silent_install.cmd" } | Remove-Item -Recurse -Force
            Start-Process -FilePath "cmd.exe" -WindowStyle Hidden -WorkingDirectory $env:TEMP `
                -ArgumentList "/c ping -n 6 127.0.0.1 >nul & rd /s /q `"\\?\$Destination`""
        } else {
            Remove-Folder $Destination
        }
        Write-Log ("Afterword is removed. The recordings, transcripts and settings are kept in " +
            "$(Join-Path $env:LOCALAPPDATA 'Afterword'); delete that folder to remove them too.")
        exit 0
    }

    # Install, update or repair.
    $version = Get-Version $Source
    $names = Read-FileList (Join-Path $Source ".afterword-files")
    if (-not $version -or $names -notcontains "app/__init__.py") {
        Stop-Install "$Source is not an unzipped Afterword release: run this from the scripts folder of the unzipped Afterword-<version> zip."
    }
    $installed = Get-Version $Destination
    Write-Log "Afterword $version from $Source into $Destination$(if ($installed) { " (Afterword $installed is there)" })"
    if ($installed -and $installed -gt $version) {
        # Updated by Afterword itself since: the list of installed apps shows the version that is there.
        $registered = Get-ItemProperty -Path $UninstallKey -ErrorAction SilentlyContinue
        if ($registered -and $registered.InstallLocation -eq $Destination -and $registered.DisplayVersion -ne "$installed") {
            Set-ItemProperty -Path $UninstallKey -Name DisplayVersion -Value "$installed"
            Write-Log "The list of installed apps now shows Afterword $installed."
        }
        Write-Log "A newer version is already installed, so nothing was changed."
        exit 0
    }
    if ($installed -and (Get-OpenAfterword)) {
        Stop-Install "Afterword is open on this computer, so nothing was changed. Try again when it is closed." $AppOpen
    }

    # The files. Those the installed version had and this one has not are removed, as an update removes them.
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    $sameFolder = $Source.TrimEnd("\") -eq $Destination  # run from the installed copy: a repair, nothing to copy
    $old = Read-FileList (Join-Path $Destination ".afterword-files")
    foreach ($name in $names | Where-Object { -not $sameFolder }) {
        $from = Join-Path $Source ($name -replace "/", "\")
        $to = Join-Path $Destination ($name -replace "/", "\")
        if (-not (Test-Path -LiteralPath $from -PathType Leaf)) {
            # An update-only zip leaves out the speaker-separation model: the installed one stays, and the model
            # check below makes sure it is the one this version needs.
            if (Test-Path -LiteralPath $to -PathType Leaf) { continue }
            throw "$from is missing from the unzipped release, and Afterword is not installed with it. Use the full Afterword-$version.zip."
        }
        New-Item -ItemType Directory -Force -Path (Split-Path $to -Parent) | Out-Null
        Copy-Item -LiteralPath $from -Destination $to -Force
    }
    foreach ($name in $old | Where-Object { $names -notcontains $_ }) {
        Remove-Item -LiteralPath (Join-Path $Destination ($name -replace "/", "\")) -Force -ErrorAction SilentlyContinue
    }
    foreach ($leftover in ".update-new", ".update-old", ".update-names") {
        Remove-Folder (Join-Path $Destination $leftover)
    }
    Write-Log "$($names.Count) files in place"

    # The steps of scripts\install.bat.
    $uv = Find-Uv
    if (-not $uv) {
        if ($UvSha256) {
            Install-CheckedUv
        } else {
            Invoke-Step "Installing uv $UvVersion, the tool that installs everything else" "powershell.exe" @(
                "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "irm https://astral.sh/uv/$UvVersion/install.ps1 | iex")
        }
        $uv = Find-Uv
        if (-not $uv) { throw "uv was installed but could not be found in $(Join-Path $env:USERPROFILE '.local\bin')." }
    }
    Invoke-Step "Installing Python and the app's libraries" $uv @("sync", "--frozen", "--no-dev")
    $python = Join-Path $Destination ".venv\Scripts\python.exe"
    Invoke-Step "Downloading and checking the speech models" $python @("scripts\setup_models.py")
    Invoke-Step "Making Afterword.exe" $python @("scripts\make_exe.py") $false
    if (-not $NoShortcuts) {
        Invoke-Step "Making the shortcuts" "powershell.exe" @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Destination "scripts\make_shortcut.ps1")) $false
        # Afterword starts in the notification area at every login from the next one on, without being opened
        # first. Only the first setup for this person switches it on; once it is off in Settings, it stays off.
        Invoke-Step "Starting Afterword at login" $python @("-X", "utf8", "-m", "app.autostart") $false
    }

    # In the person's list of installed apps, where Intune can find it too.
    New-Item -Path $UninstallKey -Force | Out-Null
    $command = Join-Path $Destination "scripts\silent_install.cmd"
    $values = @{
        DisplayName = "Afterword"
        DisplayVersion = "$version"
        InstallLocation = $Destination
        DisplayIcon = (Join-Path $Destination "app\assets\afterword.ico")
        UninstallString = "`"$command`" -Uninstall -Destination `"$Destination`""
        QuietUninstallString = "`"$command`" -Uninstall -Destination `"$Destination`""
        NoModify = 1
        NoRepair = 1
    }
    foreach ($entry in $values.GetEnumerator()) {
        $type = if ($entry.Value -is [int]) { "DWord" } else { "String" }
        New-ItemProperty -Path $UninstallKey -Name $entry.Key -Value $entry.Value -PropertyType $type -Force | Out-Null
    }
    Write-Log "Afterword $version is installed."
    exit 0
} catch {
    Stop-Install "Setup did not finish: $($_.Exception.Message) Run it again to carry on from where it stopped."
}
