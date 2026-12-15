[CmdletBinding()]
param(
    [string]$WslDistribution = '',
    [string]$WslUser = '',
    [ValidateSet('all', 'leaf', 'stream', 'zstd')][string]$Suite = 'all',
    [ValidateRange(5, 1000)][int]$Rounds = 15,
    [ValidateRange(1, 100)][int]$Warmups = 2,
    [int]$Cpu = -1
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$image = 'bolt-course:hot-leaf-20261212'
$archive = Join-Path $PSScriptRoot 'bolt-hot-leaf-image.tar.gz'
$script:DockerExitCode = 0

function Invoke-LabDocker {
    param([string[]]$DockerArguments)
    $ErrorActionPreference = 'Continue'
    if ($WslDistribution) {
        $prefix = @('-d', $WslDistribution)
        if ($WslUser) { $prefix += @('-u', $WslUser) }
        & wsl.exe @prefix --exec docker @DockerArguments
    } else {
        & docker @DockerArguments
    }
    $script:DockerExitCode = $LASTEXITCODE
}

function Convert-LabPath {
    param([string]$WindowsPath)
    if (!$WslDistribution) { return $WindowsPath }
    $ErrorActionPreference = 'Continue'
    $converted = & wsl.exe -d $WslDistribution --exec wslpath -a $WindowsPath
    if ($LASTEXITCODE -ne 0) { throw 'Could not convert the Windows path for WSL.' }
    return ($converted -join "`n").Trim()
}

function Get-LabArchiveHash {
    param([string]$ArchivePath)
    $stream = [System.IO.File]::OpenRead($ArchivePath)
    $algorithm = [System.Security.Cryptography.SHA256]::Create()
    try {
        return [System.BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant()
    } finally {
        $algorithm.Dispose()
        $stream.Dispose()
    }
}

try {
    if (!$WslDistribution -and !(Get-Command docker -ErrorAction SilentlyContinue)) {

        $ErrorActionPreference = 'Continue'
        $names = @(& wsl.exe --list --quiet | ForEach-Object { ($_ -replace "`0", '').Trim() } | Where-Object { $_ })
        $ErrorActionPreference = 'Stop'
        if ($names -contains 'Ubuntu-24.04') { $WslDistribution = 'Ubuntu-24.04' }
        elseif ($names.Count -eq 1) { $WslDistribution = $names[0] }
        else { throw 'Install Ubuntu + Docker first, or specify -WslDistribution. See README-FIRST.txt.' }
        if (!$WslUser) { $WslUser = 'root' }
        Write-Host "Using WSL distribution: $WslDistribution"

    }
    $server = ((Invoke-LabDocker -DockerArguments @('info', '--format', '{{.OSType}}/{{.Architecture}}')) -join "`n").Trim()
    if ($script:DockerExitCode -ne 0) { throw 'Docker server is unavailable. Start Docker and check account permissions.' }
    if ($server -notin @('linux/amd64', 'linux/x86_64')) { throw "Native Linux amd64 Docker server required; found $server. ARM emulation is outside this experiment." }
    $expectedHash = ((Get-Content -LiteralPath (Join-Path $PSScriptRoot 'SHA256SUMS') -Raw).Trim() -split '\s+')[0]
    $engineId = ((Invoke-LabDocker -DockerArguments @('info', '--format', '{{.ID}}')) -join "`n").Trim()
    if ($script:DockerExitCode -ne 0 -or !$engineId) { throw 'Could not identify the Docker server.' }
    $actualId = ((Invoke-LabDocker -DockerArguments @('image', 'ls', '--no-trunc', '--quiet', '--filter', "reference=$image")) -join "`n").Trim()
    if ($script:DockerExitCode -ne 0) { throw 'Could not query local Docker images.' }
    $receiptPath = Join-Path $PSScriptRoot '.local-image-receipt.txt'
    $receipt = ''
    if (Test-Path -LiteralPath $receiptPath) { $receipt = (Get-Content -LiteralPath $receiptPath -Raw).Trim() }
    if (!$actualId -or $receipt -ne "$engineId $expectedHash $actualId") {
        if (!(Test-Path -LiteralPath $archive)) { throw "Missing image archive: $archive" }
        Write-Host 'Verifying image archive SHA256...'
        $actualHash = Get-LabArchiveHash -ArchivePath $archive
        if ($actualHash -ne $expectedHash) { throw 'Image archive checksum mismatch. Copy the archive again.' }
        $dockerArchive = Convert-LabPath -WindowsPath $archive
        Invoke-LabDocker -DockerArguments @('image', 'load', '--input', $dockerArchive)
        if ($script:DockerExitCode -ne 0) { throw 'Docker image load failed.' }
        $loadedJson = (Invoke-LabDocker -DockerArguments @('image', 'inspect', $image)) -join "`n"
        if ($script:DockerExitCode -ne 0) { throw 'Could not inspect the loaded image.' }
        $loadedInfo = @($loadedJson | ConvertFrom-Json)[0]
        if ($loadedInfo.Os -ne 'linux' -or $loadedInfo.Architecture -ne 'amd64' -or $loadedInfo.Config.Labels.'io.bolt-lab.scope' -ne 'hot-leaf-packing-prototype' -or $loadedInfo.Config.Labels.'org.opencontainers.image.revision' -ne '7f77fa55566f0b105a5c37e9356fb3bd99523dbd') {
            throw 'Loaded archive does not contain the expected amd64 optimization image.'
        }
        $actualId = $loadedInfo.Id
        [System.IO.File]::WriteAllText($receiptPath, "$engineId $expectedHash $actualId", [System.Text.Encoding]::ASCII)
    }
    $job = 'bolt-experiment-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmss') + '-' + $PID
    $destination = Join-Path (Join-Path $PSScriptRoot 'results') $job
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    Write-Host "Image: $actualId`nDocker platform: $server`nContainer: $job"
    $runArgs = @('run', '--name', $job, '--network', 'none', $image, '--suite', $Suite, '--rounds', "$Rounds", '--warmups', "$Warmups")
    if ($Cpu -ge 0) { $runArgs += @('--cpu', "$Cpu") }
    Invoke-LabDocker -DockerArguments $runArgs
    $runExitCode = $script:DockerExitCode
    $dockerDestination = Convert-LabPath -WindowsPath $destination
    Invoke-LabDocker -DockerArguments @('cp', "${job}:/results/.", $dockerDestination)
    if ($script:DockerExitCode -ne 0) { throw "Could not export results. Container $job was retained for recovery." }
    Invoke-LabDocker -DockerArguments @('rm', $job) | Out-Null
    Write-Host "Exported results: $destination`nContainer exit: $runExitCode"
    if ($runExitCode -ne 0) { throw 'Experiment failed. Inspect run-status.json and the corresponding logs.' }
    $marker = Get-ChildItem -LiteralPath $destination -Filter REPRODUCE_OK -File -Recurse | Select-Object -First 1
    if (!$marker) { throw 'Missing completion marker; this run must not be treated as successful.' }
    Write-Host 'Experiment completed. Read results.csv, policy.json and the design document.'
    exit 0
} catch {
    Write-Error -Message $_.Exception.Message -ErrorAction Continue
    exit 1
}
