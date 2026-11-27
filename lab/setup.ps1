param([switch]$AcceptEula, [switch]$SkipDsh)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$state = Join-Path $repo 'mcserver/lab'
$version = '26.3'
$versionDir = Join-Path $state "minecraft/versions/$version"
New-Item -ItemType Directory -Force $versionDir | Out-Null

function Get-VerifiedFile($Uri, $Destination, $Algorithm, $Hash) {
    if ((Test-Path -LiteralPath $Destination) -and
        (Get-FileHash -LiteralPath $Destination -Algorithm $Algorithm).Hash -eq $Hash) {
        return
    }
    $part = "$Destination.part"
    & curl.exe --fail --silent --show-error --location --retry 2 --max-time 240 --output $part $Uri
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $part -Algorithm $Algorithm).Hash -ne $Hash) {
        throw "Download failed verification: $Uri"
    }
    Move-Item -LiteralPath $part -Destination $Destination -Force
}

$metadataPath = Join-Path $versionDir "$version.json"
if (!(Test-Path -LiteralPath $metadataPath)) {
    $manifest = Invoke-RestMethod 'https://piston-meta.mojang.com/mc/game/version_manifest_v2.json'
    $release = $manifest.versions | Where-Object id -eq $version
    if (!$release) { throw "Version missing from Mojang manifest: $version" }
    Get-VerifiedFile $release.url $metadataPath SHA1 $release.sha1
}
$metadata = Get-Content -LiteralPath $metadataPath -Raw | ConvertFrom-Json
if ($metadata.id -ne $version -or $metadata.javaVersion.majorVersion -ne 25) {
    throw 'Unexpected Minecraft release metadata'
}
Get-VerifiedFile $metadata.downloads.client.url (Join-Path $versionDir "$version.jar") SHA1 'e877b6a07acd633fb3bb475002175cec036e7b87'
Get-VerifiedFile $metadata.downloads.server.url (Join-Path $state "server-$version.jar") SHA1 '33680f5f2ac32864d6d7cf5e56a705fdb3e05f4c'

$runtime = 'jdk-25.0.5.1+2-jre'
$javaDir = Join-Path $state 'java25'
if (!(Test-Path -LiteralPath (Join-Path $javaDir "$runtime/bin/java.exe"))) {
    $zip = Join-Path $state 'java25.zip'
    Get-VerifiedFile 'https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.5.1%2B2/OpenJDK25U-jre_x64_windows_hotspot_25.0.5.1_2.zip' $zip SHA256 '3260A1B9899F30AC80D737DAAFC053042C525249F52D066101FBF81D78D73F25'
    Expand-Archive -LiteralPath $zip -DestinationPath $javaDir -Force
}

$python = Join-Path $repo '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) {
    & python -m venv (Join-Path $repo '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Python venv creation failed' }
}
& $python -m pip --disable-pip-version-check install 'numpy==2.4.1' 'Pillow==12.2.0'
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed' }

if (!$SkipDsh) {
    $dsh = Join-Path $state 'dsh'
    New-Item -ItemType Directory -Force $dsh | Out-Null
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'dsh-package.json') -Destination (Join-Path $dsh 'package.json')
    & npm.cmd install --prefix $dsh --cache (Join-Path $state 'npm-cache') --registry https://registry.npmjs.org --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'DSH dependency installation failed' }
}

if ($AcceptEula) {
    $server = Join-Path $state 'server'
    New-Item -ItemType Directory -Force $server | Out-Null
    Set-Content -LiteralPath (Join-Path $server 'eula.txt') -Value 'eula=true' -Encoding ascii
}
Write-Output "Lab assets ready: $state"
