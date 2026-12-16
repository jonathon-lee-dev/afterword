# Remove the zips of older versions from dist\ once they are safe on GitHub's Releases page.
#
#     powershell -ExecutionPolicy Bypass -File scripts\tidy_dist.ps1 -Keep 0.2.48
#     powershell -ExecutionPolicy Bypass -File scripts\tidy_dist.ps1 -Keep 0.2.48 -Folder "C:\one\dist;C:\two\dist"
#
# package.ps1 -Publish runs it after uploading a release. A file is removed only when it is from a version
# older than -Keep and is byte for byte the file on that version's release (GitHub's sha256 digest of the
# asset), so nothing is lost: it can always be downloaded again. Everything else stays and is named:
# a version that was never published, a file that differs from the published one, a newer version.
# -Assets is for the tests: a JSON file of {"v0.2.47": [{"name": ..., "digest": "sha256:..."}]} used
# in place of asking GitHub.

param(
    [Parameter(Mandatory = $true)][string]$Keep,
    [string[]]$Folder = @(),
    [string]$Assets = ""
)

$ErrorActionPreference = "Stop"
# Several folders, from powershell -File, come as one argument separated by ";", as in PATH.
$Folder = @($Folder | ForEach-Object { $_ -split ';' } | Where-Object { $_ })
if (-not $Folder) { $Folder = @(Join-Path (Split-Path $PSScriptRoot -Parent) "dist") }
$keepVersion = [version]$Keep

$given = $null
if ($Assets) { $given = Get-Content -Raw $Assets | ConvertFrom-Json }
$cache = @{}
# The release's files by name, with their digests; $null when the version was never published.
function Get-ReleaseDigests([string]$Tag) {
    if ($cache.ContainsKey($Tag)) { return $cache[$Tag] }
    $digests = $null
    if ($given) {
        $list = $given.$Tag
    } else {
        # "release not found" comes on the error stream, which Windows PowerShell would treat as a failure.
        $ErrorActionPreference = "Continue"
        $json = gh release view $Tag --json assets 2>$null
        $found = $LASTEXITCODE -eq 0
        $ErrorActionPreference = "Stop"
        $list = if ($found) { ($json -join "`n" | ConvertFrom-Json).assets } else { $null }
    }
    if ($null -ne $list) {
        $digests = @{}
        foreach ($asset in @($list)) { $digests[$asset.name] = "$($asset.digest)" }
    }
    $cache[$Tag] = $digests
    return $digests
}

$pattern = '^Afterword-(\d+(?:\.\d+){1,3})(?:-update)?\.zip(?:\.sha256)?$'
foreach ($dir in $Folder) {
    if (-not (Test-Path $dir)) { continue }
    foreach ($file in Get-ChildItem $dir -File | Sort-Object Name) {
        if ($file.Name -notmatch $pattern) { continue }
        $version = $Matches[1]
        if ([version]$version -ge $keepVersion) { continue }
        $digests = Get-ReleaseDigests "v$version"
        if ($null -eq $digests) {
            "Kept $($file.FullName): $version was never published."
            continue
        }
        $hash = "sha256:" + (Get-FileHash -Algorithm SHA256 $file.FullName).Hash.ToLower()
        if ($digests[$file.Name] -ne $hash) {
            "Kept $($file.FullName): it is not the file on the $version release."
            continue
        }
        Remove-Item -LiteralPath $file.FullName -Force
        "Removed $($file.FullName) (on the $version release)."
    }
}
