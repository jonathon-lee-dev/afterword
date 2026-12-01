# Build the zip to hand to someone installing Afterword (plan.md section 15).
#
#     powershell -ExecutionPolicy Bypass -File scripts\package.ps1
#
# The zip holds the committed source and the speaker-separation model folder,
# so the person installing needs no Hugging Face account. Recordings, test data,
# voiceprints and the other models are never included.

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$model = "models\speaker-diarization-community-1"
if (-not (Test-Path "$model\config.yaml")) {
    throw "The speaker-separation model is not in $model. Run scripts\setup_models.py first."
}
if (git status --porcelain) {
    Write-Warning "There are uncommitted changes. Only committed files go into the zip."
}

$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
$name = "Afterword-$version"
$stage = Join-Path $root "dist\$name"
$zip = Join-Path $root "dist\$name.zip"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
if (Test-Path $zip) { Remove-Item $zip -Force }
New-Item -ItemType Directory -Force $stage | Out-Null

# The committed source, exactly as in git.
git archive --format=zip --output "$stage.source.zip" HEAD
Expand-Archive "$stage.source.zip" -DestinationPath $stage
Remove-Item "$stage.source.zip"

# The speaker-separation model, without the download cache.
$target = Join-Path $stage $model
Copy-Item $model $target -Recurse
Remove-Item (Join-Path $target ".cache") -Recurse -Force -ErrorAction SilentlyContinue

Compress-Archive -Path $stage -DestinationPath $zip
Remove-Item $stage -Recurse -Force
"{0}  ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)
