# Build the zip to hand to someone installing Afterword (plan.md section 15).
#
#     powershell -ExecutionPolicy Bypass -File scripts\package.ps1
#
# The zip holds the committed source and the speaker-separation model folder,
# so the person installing needs no Hugging Face account. Recordings, test data,
# voiceprints and the other models are never included.
#
# git writes the zip itself, so the Mac scripts keep their "can be run" mark,
# which a zip made by Windows would lose.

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

$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
$name = "Afterword-$version"
New-Item -ItemType Directory -Force dist | Out-Null
$zip = Join-Path $root "dist\$name.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }

# The model files, each placed under its own folder inside the zip. The download cache is left out.
$extra = @()
$modelRoot = (Resolve-Path $model).Path
Get-ChildItem $modelRoot -Recurse -File | Where-Object { $_.FullName -notmatch '\\\.cache\\' } | ForEach-Object {
    $folder = $_.DirectoryName.Substring($modelRoot.Length).TrimStart('\').Replace('\', '/')
    $prefix = "$name/$model/" + $(if ($folder) { "$folder/" } else { "" })
    $extra += "--prefix=$prefix"
    $extra += "--add-file=$($_.FullName)"
}

# Then the committed source, exactly as in git.
git archive --format=zip --output $zip @extra "--prefix=$name/" HEAD
if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
"{0}  ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)
