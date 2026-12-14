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
# -Publish also puts the zip on the GitHub repository's public Releases page, as
# release v<version>, with the steps for updating. "Check for updates" in the app's
# Settings looks there, downloads the zip and installs it (app/updates.py), so the
# zip must stay the release's file, named Afterword-<version>.zip. It needs the
# GitHub CLI (gh), signed in, and the commit being packaged must already be on origin/main.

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
try {
    git archive --format=zip --output $zip @extra "--prefix=$name/" "--add-file=$list" HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
} finally {
    Remove-Item $listFolder -Recurse -Force -ErrorAction SilentlyContinue
}
"{0}  ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)

# Its SHA-256, published beside it, so a copy passed along can be checked against the one on GitHub
# (docs/INSTALL.md says how).
$checksum = "$zip.sha256"
$hash = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
[IO.File]::WriteAllText($checksum, "$hash  $name.zip`n", (New-Object Text.UTF8Encoding $false))
"SHA-256 $hash"

if (-not $Publish) { return }

# The release page is what someone sees after "Check for updates", so it says how to update.
$repository = "https://github.com/jonathon-lee-dev/afterword"
$body = @"
$Notes

## Update from an earlier version

Your recordings, transcripts, saved voices and settings are kept: they are stored apart from the app.

In Afterword, open **Settings** and click **Check for updates**. If it downloads $version and offers **Restart to update**, click that: Afterword closes, installs the new version and opens again. Nothing else is needed.

Earlier versions offer **Open download page** instead, which leads here. Then:

1. Quit Afterword. If a meeting is being processed, let it finish first. From version 0.2.8, closing the window leaves Afterword running by the clock: right-click its icon there and choose **Quit Afterword**. In earlier versions, closing the window quits it.
2. Download **$name.zip** below. Open it, then open the **$name** folder inside it.
3. Select everything in that folder (Ctrl+A) and drag it into your existing **Afterword** folder. When Windows asks, choose **Replace the files in the destination**.
4. In your Afterword folder, open **scripts** and double-click **install**. It takes a minute or two.
5. Start Afterword as usual.

## Install for the first time

Download **$name.zip** below and follow [the installation guide]($repository/blob/$tag/docs/INSTALL.md).
"@
$notesFile = Join-Path ([IO.Path]::GetTempPath()) "afterword-release-notes.md"
[IO.File]::WriteAllText($notesFile, $body.Trim(), (New-Object Text.UTF8Encoding $false))
try {
    gh release create $tag $zip $checksum --title "Afterword $version" --notes-file $notesFile --target $commit
    if ($LASTEXITCODE -ne 0) { throw "gh release create failed" }
} finally {
    Remove-Item $notesFile -ErrorAction SilentlyContinue
}
