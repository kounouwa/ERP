param(
    [string]$GuideDir = (Join-Path $HOME '.codex/worktrees/finance-guide/ERP/guide'),
    [string]$Python = 'D:/ERP/.venv/Scripts/python.exe',
    [string]$MySqlConfig = 'D:/ERP/instance/django-mysql.json',
    [string]$WifiInterface = 'WLAN'
)

$ErrorActionPreference = 'Stop'
$ssid = 'wude_main'
$root = Split-Path $PSScriptRoot -Parent
$frontend = Join-Path $root 'frontend'
$port = 4173
$guidePort = 4175
$backendPort = 8019
$children = @()

function Assert-TargetWifi {
    $connection = (netsh wlan show interfaces) -join "`n"
    if ($connection -notmatch '(?m)^\s*SSID\s*:\s*wude_main\s*$') {
        throw "Connect this computer to Wi-Fi '$ssid' before starting the LAN websites."
    }
}

Assert-TargetWifi
$addresses = @(Get-NetIPAddress -InterfaceAlias $WifiInterface -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike '169.254.*' -and $_.AddressState -eq 'Preferred' })
if ($addresses.Count -ne 1) { throw 'Expected one usable IPv4 address on the Wi-Fi interface.' }
$ip = $addresses[0].IPAddress
$site = "http://${ip}:$port"
$guide = "http://${ip}:$guidePort"
$npm = (Get-Command npm.cmd).Source
$node = (Get-Command node.exe).Source

function Build-Site($dir) {
    Push-Location $dir
    try {
        & $npm run build -- --outDir instance/lan-dist
        if ($LASTEXITCODE) { throw "Build failed in $dir" }
    } finally {
        Pop-Location
    }
}

function Start-Preview($dir, $listenPort) {
    $vite = Join-Path $dir 'node_modules/vite/bin/vite.js'
    Start-Process -FilePath $node -ArgumentList @('"' + $vite + '"', 'preview', '--host', $ip,
        '--port', $listenPort, '--strictPort', '--outDir', 'instance/lan-dist', '--bypass-lock') -WorkingDirectory $dir -WindowStyle Hidden -PassThru
}

try {
    Remove-Item Env:ERP_DJANGO_DB -ErrorAction SilentlyContinue
    $env:ERP_MYSQL_CONFIG = $MySqlConfig
    $env:DJANGO_DEBUG = '0'
    $env:DJANGO_ALLOWED_HOSTS = "$ip,127.0.0.1,localhost"
    $env:DJANGO_CSRF_ORIGINS = $site
    $env:ERP_COOKIE_NAMESPACE = 'finance_lan'
    $env:ERP_LAN_MODE = '1'
    $env:ERP_BACKEND_URL = "http://127.0.0.1:$backendPort"
    $env:VITE_ERP_SITE_URL = "$site/"
    $env:VITE_ERP_ADMIN_URL = ''
    $env:VITE_ERP_LAN_MODE = '1'
    Build-Site $frontend
    Build-Site $GuideDir
    Assert-TargetWifi
    $children += Start-Process -FilePath $Python -ArgumentList @('manage.py', 'runserver',
        "127.0.0.1:$backendPort", '--noreload') -WorkingDirectory $root -WindowStyle Hidden -PassThru
    $children += Start-Preview $frontend $port
    $children += Start-Preview $GuideDir $guidePort
    $urls = @("$site/api/erp/session/", "$guide/tutorial/")
    foreach ($url in $urls) {
        $ready = $false
        for ($attempt = 0; $attempt -lt 10 -and -not $ready; $attempt++) {
            try {
                $ready = (Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200
            } catch {
                Start-Sleep -Milliseconds 500
            }
        }
        if (-not $ready) { throw "Health check failed: $url" }
    }
    Write-Host "ERP website: $site/"
    Write-Host "Tutorial:    $guide/"
    Write-Host "LAN pilot only. Leave this window open. Ctrl+C stops both LAN sites."
    while ($true) {
        Start-Sleep -Seconds 4
        Assert-TargetWifi
        if ($children | Where-Object HasExited) { throw 'A LAN service has stopped.' }
        if (-not (Get-NetIPAddress -InterfaceAlias $WifiInterface -IPAddress $ip -ErrorAction SilentlyContinue)) {
            throw 'The Wi-Fi IP changed. Restart the LAN launcher.'
        }
    }
} finally {
    foreach ($child in $children) {
        if (-not $child.HasExited) { Stop-Process -Id $child.Id -ErrorAction SilentlyContinue }
    }
}
