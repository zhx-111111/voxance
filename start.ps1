<#
.SYNOPSIS
    不用商店、不打包，在 Windows 上直接把 voxance 跑起来。

.DESCRIPTION
    四条装法里最省心的那条：给自己的电脑建一个隔离的 .venv，装依赖，把三个模型
    下到 data\，然后启动。只动仓库目录里的东西，不污染系统 Python。

    前提：装过 Python 3.10 或更高，安装时勾了「Add python.exe to PATH」。
    没有的话先装：https://www.python.org/downloads/windows/

.EXAMPLE
    .\start.ps1
    第一次慢（下依赖 + 模型，约 300MB）；之后几秒就起来。

.EXAMPLE
    .\start.ps1 -Update
    重装依赖（改了 requirements.txt，或者某个包装坏了）。

.EXAMPLE
    .\start.ps1 -NoStart
    只做准备（装依赖 + 下模型），不启动。
#>
[CmdletBinding()]
param(
    [string]$Python = "python",
    [switch]$Update,
    [switch]$NoStart
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

function Step([string]$text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Info([string]$text) { Write-Host "    $text" }
function Fail([string]$text) { Write-Host "    $text" -ForegroundColor Yellow }

$venv = Join-Path $root ".venv"
$py = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $py)) {
    Step "检查 Python"
    $ok = $true
    try {
        & $Python --version
    } catch {
        $ok = $false
    }
    if (-not $ok -or $LASTEXITCODE -ne 0) {
        Fail "找不到 Python。装 3.10 或更高版本，安装时勾上 Add python.exe to PATH："
        Fail "  https://www.python.org/downloads/windows/"
        Fail "装完重开一个 PowerShell 窗口，再跑一次 .\start.ps1"
        exit 1
    }
    Step "建虚拟环境 .venv"
    & $Python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "venv 创建失败" }
}

$marker = Join-Path $venv "Lib\site-packages\sherpa_onnx"
if ($Update -or -not (Test-Path $marker)) {
    Step "装依赖（首次约 3-6 分钟，下载量约 200MB）"
    & $py -m pip install --upgrade pip
    & $py -m pip install -r (Join-Path $root "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "依赖安装失败，看上面第一条红字" }
}

$asr = Join-Path $root "data\sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
if (-not (Test-Path $asr)) {
    Step "下模型（识别 230MB + 唤醒词 + 声纹，只做一次，断了重跑会续传）"
    & $py -m voxance --prepare
    if ($LASTEXITCODE -ne 0) { throw "模型下载失败，再跑一次 .\start.ps1" }
}

if ($NoStart) {
    Step "就绪（-NoStart，不启动）"
    Info "手动启动：`"$py`" -m voxance"
    exit 0
}

Step "启动 voxance"
Info "唤醒词：希沃希沃 / seewo seewo；热键 Ctrl+Alt+Space"
Info "大模型接口（可选）在网页管理站配：https://tiana-odnq0enxzm7d.pages.dev/"
Info "不配也能用：唤醒、网格点选、标记、快捷多步操作、开应用全在本地"
& $py -m voxance
