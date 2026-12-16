param(
    [Parameter(Mandatory)][string]$Baseline,
    [Parameter(Mandatory)][string]$Candidate,
    [Parameter(Mandatory)][string]$Results
)

$ErrorActionPreference = 'Stop'
$state = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'com.follow\WONDERX V1'
if (Test-Path -LiteralPath $state) { throw 'SMOKE_STATE_DIRECTORY_ALREADY_EXISTS' }
$pipeRoot = '\\.\pipe\'
$env:FLCLASH_CI_SMOKE = '1'
$env:FLCLASH_ACCEPT_DISCLAIMER = '1'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Run-Installer([string]$Path, [string]$Directory) {
    $arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-',
              ('/DIR="{0}"' -f $Directory))
    $result = Start-Process -FilePath $Path -ArgumentList $arguments -Wait -PassThru
    if ($result.ExitCode -ne 0) { throw "SMOKE_INSTALLER_EXIT=$($result.ExitCode)" }
}

function Stop-TestProcesses([string]$Directory) {
    $prefix = $Directory + [IO.Path]::DirectorySeparatorChar
    $owned = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
    })
    foreach ($item in $owned) {
        Stop-Process -Id $item.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

function Start-AndCapture([string]$Directory, [string]$Image) {
    $previousPipes = @([IO.Directory]::GetFiles($pipeRoot))
    $exe = Join-Path $Directory 'WONDERX-V1.exe'
    $core = Join-Path $Directory 'FlClashCore.exe'
    $proc = Start-Process -FilePath $exe -WorkingDirectory $Directory -PassThru
    try {
        $deadline = (Get-Date).AddSeconds(45)
        $ready = $false
        while ((Get-Date) -lt $deadline) {
            $proc.Refresh()
            if ($proc.HasExited) { throw "SMOKE_APP_EXIT=$($proc.ExitCode)" }
            $coreProcess = Get-CimInstance Win32_Process -Filter "Name = 'FlClashCore.exe'" |
                Where-Object { $_.ExecutablePath -ieq $core } | Select-Object -First 1
            $newPipe = @( [IO.Directory]::GetFiles($pipeRoot) | Where-Object {
                $_ -like '*FlClashCore_*' -and $_ -notin $previousPipes
            } )
            if ($coreProcess -and $newPipe.Length -gt 0) {
                $ready = $true
                break
            }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) { throw 'SMOKE_CORE_OR_IPC_NOT_READY' }
        Start-Sleep -Seconds 5
        $proc.Refresh()
        if ($proc.HasExited) { throw "SMOKE_APP_EXIT=$($proc.ExitCode)" }
        $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
        $bitmap = [System.Drawing.Bitmap]::new($bounds.Width, $bounds.Height)
        try {
            $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
            try { $graphics.CopyFromScreen($bounds.Location, [Drawing.Point]::Empty, $bounds.Size) }
            finally { $graphics.Dispose() }
            $bitmap.Save($Image, [Drawing.Imaging.ImageFormat]::Png)
        } finally { $bitmap.Dispose() }
    } finally { Stop-TestProcesses $Directory }
}

New-Item -ItemType Directory -Path $Results | Out-Null
for ($round = 1; $round -le 3; $round++) {
    $work = Join-Path $env:RUNNER_TEMP ('v1-runtime-' + [Guid]::NewGuid())
    $roundDir = Join-Path $Results "round-$round"
    New-Item -ItemType Directory -Path $work, $roundDir | Out-Null
    $phase = 'BASELINE_INSTALL'
    $primaryFailure = $null
    $cleanupExit = $null
    try {
        Run-Installer $Baseline $work
        $phase = 'BASELINE_SEED'
        New-Item -ItemType Directory -Path $state -Force | Out-Null
        $prefs = Join-Path $state 'shared_preferences.json'
        $fixture = '{"appSettingProps":{"acceptedDisclaimerVersion":1,"autoCheckUpdate":false},"themeProps":{"themeMode":"dark"}}'
        @{'flutter.config'=$fixture} | ConvertTo-Json -Compress | Set-Content -LiteralPath $prefs -Encoding utf8NoBOM
        $phase = 'BASELINE_RUNTIME'
        Start-AndCapture $work (Join-Path $roundDir 'baseline.png')
        $phase = 'BASELINE_PREFS_READ'
        $before = Get-Content -LiteralPath $prefs -Raw | ConvertFrom-Json
        if (-not $before.'flutter.config') { throw 'SMOKE_BASELINE_CONFIG_MISSING' }
        $beforeLaunchState = $before.'flutter.config' | ConvertFrom-Json
        if ($beforeLaunchState.appSettingProps.autoCheckUpdate -ne $false -or
            $beforeLaunchState.themeProps.themeMode -ne 'dark') { throw 'SMOKE_BASELINE_FIXTURE_NOT_RETAINED' }
        $phase = 'CANDIDATE_INSTALL'
        Run-Installer $Candidate $work
        $phase = 'CANDIDATE_PREFS_BEFORE_LAUNCH'
        $after = Get-Content -LiteralPath $prefs -Raw | ConvertFrom-Json
        if ($before.'flutter.config' -cne $after.'flutter.config') { throw 'SMOKE_CONFIG_CHANGED_DURING_INSTALL' }
        $phase = 'CANDIDATE_RUNTIME'
        Start-AndCapture $work (Join-Path $roundDir 'preview.png')
        $phase = 'CANDIDATE_PREFS_AFTER_LAUNCH'
        $view = Get-Content -LiteralPath $prefs -Raw | ConvertFrom-Json
        $afterLaunch = $view.'flutter.config' | ConvertFrom-Json
        if ($afterLaunch.appSettingProps.autoCheckUpdate -ne $false -or
            $afterLaunch.themeProps.themeMode -ne 'dark') { throw 'SMOKE_CONFIG_NOT_PRESERVED' }
    } catch {
        $primaryFailure = $_.Exception.Message
        Write-Output "SMOKE_PHASE_$phase"
        if ($primaryFailure -match '^SMOKE_[A-Z_]+(?:=-?[0-9]+)?$') { Write-Output $primaryFailure }
    }
    try {
        Stop-TestProcesses $work
        $uninstaller = Get-ChildItem -LiteralPath $work -Filter 'unins*.exe' | Select-Object -First 1
        if ($uninstaller) {
            $arguments = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',
                           ('/LOG="{0}"' -f (Join-Path $work 'uninstall.log')))
            $cleanup = Start-Process -FilePath $uninstaller.FullName -WorkingDirectory $env:RUNNER_TEMP -ArgumentList $arguments -Wait -PassThru
            $cleanupExit = $cleanup.ExitCode
            if ($cleanupExit -ne 0) { Write-Output "SMOKE_UNINSTALLER_EXIT=$cleanupExit" }
        }
        if (Test-Path -LiteralPath $state) { Remove-Item -LiteralPath $state -Recurse -Force }
        Remove-Item -LiteralPath $work -Recurse -Force
    } catch {
        Write-Output 'SMOKE_STATE_RESET_FAILED'
        if ($null -eq $primaryFailure) { throw 'SMOKE_STATE_RESET_FAILED' }
    }
    if ($null -ne $primaryFailure) { throw "SMOKE_UPGRADE_FAILED_AT_$phase" }
    @{ round=$round; install=$true; appAndCore=$true; fixturePreferencePreserved=$true;
       cleanupExit=$cleanupExit } |
        ConvertTo-Json -Compress | Set-Content -LiteralPath (Join-Path $roundDir 'receipt.json') -Encoding utf8NoBOM
}
