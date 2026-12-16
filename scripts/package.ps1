# Build the zip to hand to someone installing Afterword (plan.md section 15).
#
#     powershell -ExecutionPolicy Bypass -File scripts\package.ps1
#     powershell -ExecutionPolicy Bypass -File scripts\package.ps1 -Publish -Notes "What is new in this version"
#
# The zip holds the committed source and the speaker-separation model folder,
# so the person installing needs no Hugging Face account. Recordings, test data,
# voiceprints and the other models are never included.
#
# git writes the zip itself, so the Mac scripts keep their "can be run" mark,
# which a zip made by Windows would lose.
#
# It also builds Afterword-<version>-update.zip, the same without the speaker-separation
# model: about 2 MB instead of 32, for updating a copy that is already installed.
#
# The zips and their .sha256 files are what is sent to the people who use Afterword: in
# Settings, "Install update from file" checks the zip (against the .sha256 file, if it
# is beside it) and installs it (app/updates.py).
#
# -Publish also puts all four files on the private repository's Releases page, as release
# v<version>, with the steps for updating, so whoever supports Afterword can fetch them
# there to send on. (Versions 0.2.25 to 0.2.37 looked there with "Check for updates"; since
# the repository became private they cannot, and are updated once by hand.) It needs the
# GitHub CLI (gh), signed in, and the commit being packaged must already be on origin/main.
# Afterwards it removes older versions' zips from dist\ when they match their release (scripts\tidy_dist.ps1).

param(
    [switch]$Publish,
    [string]$Notes = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$model = "models/speaker-diarization-community-1"
if (-not (Test-Path "$model/config.yaml")) {
    throw "The speaker-separation model is not in $model. Run scripts\setup_models.py first."
}
if (git status --porcelain) {
    Write-Warning "There are uncommitted changes. Only committed files go into the zip."
}

# The version of the commit being packed, not of the file on disk, which may hold an uncommitted bump.
$version = ((git show HEAD:pyproject.toml) | Select-String -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
if (-not $version) { throw "No version in the committed pyproject.toml." }
$name = "Afterword-$version"
$tag = "v$version"
$commit = (git rev-parse HEAD).Trim()

# Before building, so a refusal costs nothing: a published version must be on GitHub's main and must be new.
if ($Publish) {
    git fetch --quiet origin
    git merge-base --is-ancestor $commit origin/main
    if ($LASTEXITCODE -ne 0) { throw "This commit is not on origin/main yet. Merge it first, then publish." }
    # "release not found" comes on the error stream, which Windows PowerShell would treat as a failure.
    $ErrorActionPreference = "Continue"
    gh release view $tag 2>&1 | Out-Null
    $exists = $LASTEXITCODE -eq 0
    $ErrorActionPreference = "Stop"
    if ($exists) { throw "Release $tag is already published. Bump the version first." }
}
New-Item -ItemType Directory -Force dist | Out-Null
$zip = Join-Path $root "dist\$name.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }

# The model files, each placed under its own folder inside the zip. The download cache is left out,
# and so are the files the app makes from the model on each computer (app/pipeline/onnx_models.py):
# setup makes those again, and checks them against the model there.
$made = @('segmentation\model.onnx', 'embedding\backbone.onnx', 'embedding\head.npz')
$extra = @()
$modelRoot = (Resolve-Path $model).Path
# Each model file goes in only if it is the file Afterword was tested with (scripts/model_hashes.json, as
# setup_models.py checks): the pyannote weights are loaded with pickle, so a changed file could run code.
$hashes = (git show HEAD:scripts/model_hashes.json) -join "`n" | ConvertFrom-Json
$models = Get-ChildItem $modelRoot -Recurse -File | Where-Object {
    $_.FullName -notmatch '\\\.cache\\' -and $_.Name -notmatch '\.partial' -and
    $made -notcontains $_.FullName.Substring($modelRoot.Length).TrimStart('\')
}
foreach ($file in $models) {
    $listed = "speaker-diarization-community-1/" + $file.FullName.Substring($modelRoot.Length).TrimStart('\').Replace('\', '/')
    $expected = $hashes.$listed
    if (-not $expected) { throw "$listed is not in scripts/model_hashes.json, so it is not packed." }
    if ((Get-FileHash -Algorithm SHA256 $file.FullName).Hash.ToLower() -ne $expected) {
        throw "$listed does not match scripts/model_hashes.json. Download it again with scripts\setup_models.py."
    }
}
$models | ForEach-Object {
    $folder = $_.DirectoryName.Substring($modelRoot.Length).TrimStart('\').Replace('\', '/')
    $prefix = "$name/$model/" + $(if ($folder) { "$folder/" } else { "" })
    $extra += "--prefix=$prefix"
    $extra += "--add-file=$($_.FullName)"
}

# Then the committed source, exactly as in git.
git archive --format=zip --output $zip @extra "--prefix=$name/" HEAD
if ($LASTEXITCODE -ne 0) { throw "git archive failed" }

# Made again with .afterword-files added: the list of the zip's files. The next update reads it from the installed
# folder to remove the files a newer version no longer has (app/update_runner.py).
Add-Type -AssemblyName System.IO.Compression.FileSystem
$reader = [IO.Compression.ZipFile]::OpenRead($zip)
try {
    $files = @($reader.Entries | Where-Object { -not $_.FullName.EndsWith('/') } | ForEach-Object { $_.FullName.Substring($name.Length + 1) })
} finally {
    $reader.Dispose()
}
$listFolder = Join-Path ([IO.Path]::GetTempPath()) "afterword-file-list"
New-Item -ItemType Directory -Force $listFolder | Out-Null
$list = Join-Path $listFolder ".afterword-files"
[IO.File]::WriteAllText($list, ((@($files) + '.afterword-files' | Sort-Object) -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))
Remove-Item $zip -Force
# The update-only zip: the same, without the speaker-separation model (about 30 MB of the full zip's 32), so it
# is small enough to email. Its .afterword-files still lists the model, so an update keeps the installed one
# (app/update_runner.py); Install update from file first checks it is the model this version was tested with.
# A first install, or a copy whose model is missing or different, needs the full zip.
$updateZip = Join-Path $root "dist\$name-update.zip"
if (Test-Path $updateZip) { Remove-Item $updateZip -Force }
try {
    git archive --format=zip --output $zip @extra "--prefix=$name/" "--add-file=$list" HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
    git archive --format=zip --output $updateZip "--prefix=$name/" "--add-file=$list" HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
} finally {
    Remove-Item $listFolder -Recurse -Force -ErrorAction SilentlyContinue
}

# Each zip's SHA-256, beside it, so a copy sent on can be checked: Install update from file checks the zip
# against it when it is saved beside the zip (docs/INSTALL.md says how to check it by hand).
function Write-Checksum([string]$Path) {
    $hash = (Get-FileHash -Algorithm SHA256 $Path).Hash.ToLower()
    [IO.File]::WriteAllText("$Path.sha256", "$hash  $(Split-Path $Path -Leaf)`n", (New-Object Text.UTF8Encoding $false))
    "{0}  ({1:N1} MB)  SHA-256 {2}" -f $Path, ((Get-Item $Path).Length / 1MB), $hash
}
Write-Checksum $zip
Write-Checksum $updateZip
$checksum = "$zip.sha256"
$updateChecksum = "$updateZip.sha256"

if (-not $Publish) { return }

# The release page says which file to send and how each copy is updated.
$repository = "https://github.com/jonathon-lee-dev/afterword"
# The ellipsis of "Install update from file", as in the app's Settings, written as its number (U+2026). Windows
# PowerShell 5.1 reads a script saved without a byte-order mark as ANSI, so the character itself came out as
# three garbled ones on the release page. Keep this file ASCII (tests/test_powershell_scripts.py).
$ellipsis = [char]0x2026
$body = @"
$Notes

## Update a copy of Afterword

Recordings, transcripts, saved voices and settings are kept: they are stored apart from the app.

**If its Settings has Install update from file$ellipsis**, send **$name-update.zip** and its .sha256 file (or the full **$name.zip**). In Afterword: Settings, **Install update from file$ellipsis**, choose the zip, then **Restart to update**. Afterword closes, installs the new version and opens again.

**If it has Check for updates instead** (0.2.37 and earlier), that no longer finds anything, as the repository is private. Update it once by hand with the full **$name.zip**, signed in as the person who uses Afterword: run **scripts\silent_install.cmd** from the unzipped folder, or:

1. Quit Afterword: right-click its icon by the clock and choose **Quit Afterword**. If a meeting is being processed, let it finish first.
2. Open **$name.zip**, then the **$name** folder inside it.
3. Select everything in that folder (Ctrl+A) and drag it into your existing **Afterword** folder. When Windows asks, choose **Replace the files in the destination**.
4. In your Afterword folder, open **scripts** and double-click **install**. It takes a minute or two.
5. Start Afterword as usual.

## Install for the first time

Download **$name.zip** below and follow [the installation guide]($repository/blob/$tag/docs/INSTALL.md).
"@
$notesFile = Join-Path ([IO.Path]::GetTempPath()) "afterword-release-notes.md"
[IO.File]::WriteAllText($notesFile, $body.Trim(), (New-Object Text.UTF8Encoding $false))
try {
    gh release create $tag $zip $checksum $updateZip $updateChecksum --title "Afterword $version" --notes-file $notesFile --target $commit
    if ($LASTEXITCODE -ne 0) { throw "gh release create failed" }
} finally {
    Remove-Item $notesFile -ErrorAction SilentlyContinue
}

# Once the release is up, the older zips are on GitHub and dist\ needs only this one. A release is usually
# published from a scratch worktree, so the main folder's dist\ (where the zips are kept) gets a copy of the
# new files and is tidied too.
# The release is published by now, so a problem here is only a warning.
try {
    $folders = @(Join-Path $root "dist")
    $common = (git rev-parse --path-format=absolute --git-common-dir).Trim()
    $mainDist = Join-Path (Split-Path $common -Parent) "dist"
    if ((Resolve-Path $folders[0]).Path -ne [IO.Path]::GetFullPath($mainDist)) {
        New-Item -ItemType Directory -Force $mainDist | Out-Null
        Copy-Item $zip, $checksum, $updateZip, $updateChecksum $mainDist -Force
        $folders += $mainDist
    }
    & (Join-Path $PSScriptRoot "tidy_dist.ps1") -Keep $version -Folder $folders
} catch {
    Write-Warning "Release $tag is published, but dist\ was not tidied: $_"
}
