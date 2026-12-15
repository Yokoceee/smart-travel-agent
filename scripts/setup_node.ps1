# 安装项目内可移植 Node.js（无需管理员权限，不污染系统）
#
# 用法:  powershell -ExecutionPolicy Bypass -File scripts\setup_node.ps1

$ErrorActionPreference = "Stop"

$NodeVersion = "v24.21.0"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ToolsDir = Join-Path $Root ".tools"
$NodeDir = Join-Path $ToolsDir "node"
$ZipPath = Join-Path $ToolsDir "node.zip"
$Url = "https://nodejs.org/dist/$NodeVersion/node-$NodeVersion-win-x64.zip"

New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null

if (Test-Path (Join-Path $NodeDir "npm.cmd")) {
    Write-Host "[skip] Node 已存在于 $NodeDir"
} else {
    Write-Host "[1/3] 下载 Node $NodeVersion ..."
    Invoke-WebRequest -Uri $Url -OutFile $ZipPath -UseBasicParsing

    Write-Host "[2/3] 解压 ..."
    Expand-Archive -Path $ZipPath -DestinationPath $ToolsDir -Force
    Move-Item -LiteralPath (Join-Path $ToolsDir "node-$NodeVersion-win-x64") `
              -Destination $NodeDir -Force
}

Write-Host "[3/3] 安装 CLI 依赖 ..."
$env:Path = "$NodeDir;" + $env:Path
& (Join-Path $NodeDir "npm.cmd") i -g "@fly-ai/flyai-cli" "@amap/amap-maps-mcp-server"

Write-Host ""
Write-Host "完成。Node : $NodeDir"
Write-Host "     flyai: $(Join-Path $NodeDir 'flyai.cmd')"
Write-Host ""
Write-Host "提示: PowerShell 可能禁止运行 npm.ps1，请使用 npm.cmd / npx.cmd 形式。"

