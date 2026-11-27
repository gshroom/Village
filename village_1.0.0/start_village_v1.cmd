@echo off
setlocal
chcp 65001 >nul
set "VILLAGE_LAUNCH_FILE=%~f0"
set "VILLAGE_LAUNCH_OPTION=%~1"
powershell.exe -NoLogo -NoProfile -STA -Command "$source = [IO.File]::ReadAllText($env:VILLAGE_LAUNCH_FILE); $marker = '# === VILLAGE POWERSHELL ==='; & ([ScriptBlock]::Create($source.Substring($source.LastIndexOf($marker) + $marker.Length)))"
exit /b %errorlevel%
# === VILLAGE POWERSHELL ===
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Select-File($title, $filter) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    try {
        $dialog.Title = $title
        $dialog.Filter = $filter
        if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) {
            throw '파일 선택을 취소했어요.'
        }
        return $dialog.FileName
    }
    finally { $dialog.Dispose() }
}

function Get-UnityDataPath($exe) {
    $directory = Split-Path -LiteralPath $exe
    $stem = [IO.Path]::GetFileNameWithoutExtension($exe)
    return Join-Path $directory ($stem + '_Data')
}

function Find-Python($directory) {
    $venv = Join-Path $directory '.venv\Scripts\python.exe'
    $candidates = @(@{ Path = $venv; Prefix = @() })
    foreach ($name in @('py.exe', 'python.exe')) {
        $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($command) {
            $prefix = @()
            if ($name -eq 'py.exe') { $prefix = @('-3') }
            $candidates += @{ Path = $command.Source; Prefix = $prefix }
        }
    }
    foreach ($candidate in $candidates) {
        if (-not (Test-Path -LiteralPath $candidate.Path -PathType Leaf)) { continue }
        $prefix = $candidate.Prefix
        $pythonPath = $candidate.Path
        try {
            $versionCheck = & $pythonPath @prefix -B -c 'import sys; print(int(sys.version_info >= (3, 10)))' 2>$null
            if ($LASTEXITCODE -eq 0 -and $versionCheck -eq '1') { return $candidate }
        }
        catch { }
    }
    throw '실행 가능한 Python 3.10 이상을 찾지 못했어요. 서버를 실행하는 PC에 Python 3.10 이상을 설치해 주세요.'
}

function Test-TcpPort([int]$port) {
    $client = New-Object Net.Sockets.TcpClient
    try {
        $connection = $client.ConnectAsync('127.0.0.1', $port)
        return ($connection.Wait(400) -and $client.Connected)
    }
    catch { return $false }
    finally { $client.Dispose() }
}

function Wait-ForVillageServer($process, $url) {
    $deadline = [DateTime]::UtcNow.AddSeconds(25)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($process.HasExited) { throw "서버가 종료됐어요. 종료 코드 $($process.ExitCode)" }
        try {
            $preview = Invoke-RestMethod -Uri "$url/api/preview" -TimeoutSec 2
            if ($preview.PSObject.Properties['preview']) { return }
        }
        catch { }
        Start-Sleep -Milliseconds 250
    }
    throw '25초 안에 v1 서버의 Unity 미리보기 주소가 응답하지 않았어요.'
}

$serverProcess = $null
$stdout = $null
$stderr = $null
$exitCode = 0
try {
    $settingsPath = [IO.Path]::ChangeExtension($env:VILLAGE_LAUNCH_FILE, '.settings.json')
    $option = $env:VILLAGE_LAUNCH_OPTION
    $settings = $null
    if ($option -ne '--setup' -and (Test-Path -LiteralPath $settingsPath -PathType Leaf)) {
        $settings = Get-Content -LiteralPath $settingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    }

    if (-not $settings -or -not $settings.serverLauncher -or -not $settings.unityExe -or
        -not (Test-Path -LiteralPath $settings.serverLauncher -PathType Leaf) -or
        -not (Test-Path -LiteralPath $settings.unityExe -PathType Leaf)) {
        $settings = [pscustomobject]@{
            serverLauncher = Select-File 'Unity 미리보기가 연결된 village_v1 폴더의 start_web_server.cmd를 선택하세요' '서버 실행 파일 (start_web_server.cmd)|start_web_server.cmd'
            unityExe = Select-File '완성한 Unity 빌드의 .exe 파일을 선택하세요' 'Unity 실행 파일 (*.exe)|*.exe'
            port = 8766
        }
    }
    if ($option -match '^\d{1,5}$') { $settings.port = [int]$option }
    $port = [int]$settings.port
    if ($port -lt 1 -or $port -gt 65535) { throw '포트는 1~65535 사이여야 해요.' }

    $serverDirectory = Split-Path -LiteralPath $settings.serverLauncher
    $serverSource = Join-Path $serverDirectory 'village_web\server.py'
    if (-not (Test-Path -LiteralPath $serverSource -PathType Leaf) -or
        -not (Select-String -LiteralPath $serverSource -SimpleMatch '/api/preview' -Quiet)) {
        throw '선택한 폴더의 서버에 /api/preview가 없어요. 기존 Unity와 연동해서 사용한 v1 작업본의 start_web_server.cmd를 선택해 주세요.'
    }
    if (-not (Test-Path -LiteralPath (Get-UnityDataPath $settings.unityExe) -PathType Container)) {
        throw 'Unity 실행 파일 옆에 같은 이름의 _Data 폴더가 없어요. 빌드 결과 전체가 들어 있는 폴더의 .exe를 선택해 주세요.'
    }
    if (Test-TcpPort $port) {
        throw "포트 $port 를 이미 사용하고 있어요. 실행 중인 기존 서버를 먼저 종료한 뒤 다시 실행해 주세요."
    }

    $python = Find-Python $serverDirectory
    $settings | ConvertTo-Json | Set-Content -LiteralPath $settingsPath -Encoding UTF8
    $logDirectory = Join-Path ([IO.Path]::GetTempPath()) 'village-v1-launch'
    New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
    $runId = [Guid]::NewGuid().ToString('N')
    $stdout = Join-Path $logDirectory "$runId.stdout.log"
    $stderr = Join-Path $logDirectory "$runId.stderr.log"
    $arguments = @($python.Prefix) + @('-B', '-u', '-X', 'utf8', 'village_web/server.py', '--host', '0.0.0.0', '--port', [string]$port)
    $serverProcess = Start-Process -FilePath $python.Path -ArgumentList $arguments `
        -WorkingDirectory $serverDirectory -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr

    $url = "http://127.0.0.1:$port"
    Write-Host "서버 준비 중 · $url"
    Wait-ForVillageServer $serverProcess $url

    $unity = Start-Process -FilePath $settings.unityExe -WorkingDirectory (Split-Path -LiteralPath $settings.unityExe) -PassThru
    try { Start-Process $url }
    catch { Write-Warning "브라우저에서 직접 열어 주세요. $url" }
    Write-Host 'Unity가 실행됐어요. 체험이 끝날 때까지 이 창을 열어 두세요.'
    $unity.WaitForExit()
    if (-not $serverProcess.HasExited) {
        [void](Read-Host '웹 체험을 마친 뒤 서버를 종료하려면 Enter를 누르세요')
    }
}
catch {
    $exitCode = 1
    Write-Host ("오류: " + $_.Exception.Message) -ForegroundColor Red
    if ($stderr -and (Test-Path -LiteralPath $stderr)) {
        Get-Content -LiteralPath $stderr -Encoding UTF8 -Tail 12 | Write-Host
        Write-Host "서버 로그: $stdout / $stderr"
    }
    Write-Host '경로를 다시 선택하려면 PowerShell에서 .\start_village_v1.cmd --setup 을 실행하세요.'
}
finally {
    if ($serverProcess -and -not $serverProcess.HasExited) {
        try { $serverProcess.Kill(); [void]$serverProcess.WaitForExit(3000) }
        catch { }
    }
}
if ($exitCode -ne 0) { [void](Read-Host 'Enter를 누르면 닫혀요') }
exit $exitCode
