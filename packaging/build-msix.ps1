<#
.SYNOPSIS
    把 voxance 打成 MSIX：可直接提交微软商店，也可本机侧载调试。

.DESCRIPTION
    四步走：生成图标 -> PyInstaller 打成 onedir -> 组装包目录 -> MakeAppx 打包。
    商店提交只要 .msix 文件；本机侧载再加 -SelfSign（自签证书）和 -Install（直接装上）。

.PARAMETER Version
    MSIX 版本号（四段，如 1.0.0.0）。不传就读 voxance/__init__.py 里的 __version__ 补成四段。
    每次上架必须比上一次大，否则 Partner Center 拒收。

.PARAMETER IdentityName
    包标识 Name。本机侧载随便写；**提交商店必须换成 Partner Center「应用标识」里的 Name**。

.PARAMETER Publisher
    包标识 Publisher，必须是完整 DN 串（CN=...）。本机侧载用自签证书的主体；
    **提交商店必须换成 Partner Center 分配的那个**，照抄，别手打。

.PARAMETER IdentityFile
    从 JSON 文件读身份三件套（identity_name / publisher / publisher_display_name）。
    不传就用 packaging\identity.json（存在才读）；再没有才用本机占位值 Voxance.Local。
    提交商店时把 Partner Center「应用标识」页那三个值抄进这个文件，只抄一次，之后每次出包都不用再打。

.PARAMETER NoStartupTask
    把清单里 windows.startupTask 那一段去掉。开机自启在商店审核里是敏感项，
    报错或问询时用这个开关出个不带自启的包。

.PARAMETER SkipBuild
    跳过 PyInstaller，直接拿 build\dist\voxance 现成产物重新组装（改清单时省时间）。

.EXAMPLE
    # 本机装上试用（自动生成开发证书并签名）
    .\packaging\build-msix.ps1 -SelfSign -Install

.EXAMPLE
    # 出商店提交包：身份三件套已经写进 packaging\identity.json
    .\packaging\build-msix.ps1 -Version 1.0.0.0

.EXAMPLE
    # 不写文件，直接传参
    .\packaging\build-msix.ps1 -IdentityName 12345ABCDE.voxance `
        -Publisher "CN=0A1B2C3D-...." -PublisherDisplayName "zhx"
#>
[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$IdentityName = "",
    [string]$Publisher = "",
    [string]$PublisherDisplayName = "",
    [string]$IdentityFile = "",
    [ValidateSet("x64", "arm64")]
    [string]$Arch = "x64",
    [switch]$SelfSign,
    [switch]$Install,
    [switch]$NoStartupTask,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$build = Join-Path $root "build"

function Step([string]$text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Warn([string]$text) { Write-Host "    $text" -ForegroundColor Yellow }
function Info([string]$text) { Write-Host "    $text" }

# ---------------------------------------------------------------- 版本
if (-not $Version) {
    $initPath = Join-Path $root "voxance\__init__.py"
    $init = Get-Content $initPath -Raw
    if ($init -match '__version__\s*=\s*"([^"]+)"') { $Version = $Matches[1] } else { $Version = "0.1.0" }
}
$parts = @($Version.Split("."))
while ($parts.Count -lt 4) { $parts += "0" }
$msixVersion = ($parts[0..3] -join ".")

# ---------------------------------------------------------------- 身份（Partner Center 三件套）
# 这三个值手打最容易出错，报「清单标识不匹配」，所以支持写进一个 JSON 只抄一次。
$idPath = if ($IdentityFile) { $IdentityFile } else { Join-Path $root "packaging\identity.json" }
$idSource = "参数"
if (Test-Path $idPath) {
    try {
        $id = Get-Content $idPath -Raw | ConvertFrom-Json
    } catch {
        Warn "读不了 $idPath（JSON 格式不对）：$($_.Exception.Message)"
        exit 1
    }
    if (-not $IdentityName -and $id.identity_name) { $IdentityName = [string]$id.identity_name }
    if (-not $Publisher -and $id.publisher) { $Publisher = [string]$id.publisher }
    if (-not $PublisherDisplayName -and $id.publisher_display_name) {
        $PublisherDisplayName = [string]$id.publisher_display_name
    }
    if ($id.identity_name -or $id.publisher) { $idSource = (Split-Path $idPath -Leaf) }
}
if (-not $IdentityName) { $IdentityName = "Voxance.Local" }
if (-not $Publisher) { $Publisher = "CN=Voxance.Local" }
if (-not $PublisherDisplayName) { $PublisherDisplayName = "voxance" }

Step "voxance MSIX 打包"
Info "版本      $msixVersion"
Info "Identity  $IdentityName"
Info "Publisher $Publisher"
Info "架构      $Arch"
Info "身份来源  $idSource"

# ---------------------------------------------------------------- 工具链
Step "检查工具链"

$missing = @()
foreach ($mod in @("PyInstaller", "PIL")) {
    python -c "import $mod" 2>$null
    if ($LASTEXITCODE -ne 0) { $missing += $mod }
}
if ($missing.Count -gt 0) {
    Warn "缺少 Python 模块：$($missing -join ', ')"
    Warn "先跑：pip install -r requirements.txt pyinstaller"
    exit 1
}

function Find-SdkTool([string]$name) {
    $candidates = @()
    $kits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
    if (Test-Path $kits) {
        $candidates += Get-ChildItem $kits -Directory | Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "$Arch\$name.exe" }
    }
    $cmd = Get-Command "$name.exe" -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }
    foreach ($c in $candidates) { if ($c -and (Test-Path $c)) { return $c } }
    return $null
}

$makeappx = Find-SdkTool "makeappx"
if (-not $makeappx) {
    Warn "找不到 makeappx.exe"
    Warn "装 Windows SDK 时勾上「Windows SDK Signing Tools」和 MSIX 打包工具，"
    Warn "或者只装 MSIX Packaging Tool（商店里免费）后再跑一次。"
    exit 1
}
Info "makeappx  $makeappx"

$signtool = Find-SdkTool "signtool"
if (-not $signtool) { Warn "找不到 signtool.exe（只影响 -SelfSign，不影响出包）" }

# ---------------------------------------------------------------- 图标
Step "生成图标"
Push-Location $root
try {
    python packaging\make_assets.py
    if ($LASTEXITCODE -ne 0) { throw "图标生成失败" }
} finally {
    Pop-Location
}

# ---------------------------------------------------------------- exe
if ($SkipBuild) {
    Step "跳过 PyInstaller（用现成 build\dist\voxance）"
} else {
    Step "PyInstaller 打包（首次约 3-8 分钟）"
    Warn "产物是 windowed exe，没有控制台；要看日志先设 `$env:VOXANCE_CONSOLE=1 重新打包"
    Push-Location $root
    try {
        python -m PyInstaller packaging\voxance.spec --noconfirm --clean `
            --distpath (Join-Path $build "dist") --workpath (Join-Path $build "work")
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败" }
    } finally {
        Pop-Location
    }
}

$payload = Join-Path $build "dist\voxance"
if (-not (Test-Path (Join-Path $payload "voxance.exe"))) {
    Warn "没找到 $payload\voxance.exe"
    exit 1
}

# ---------------------------------------------------------------- 组装
Step "组装包目录"
$stage = Join-Path $build "msix-staging"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage | Out-Null
New-Item -ItemType Directory -Path (Join-Path $stage "Assets") | Out-Null

$manifest = Get-Content (Join-Path $root "packaging\AppxManifest.xml") -Raw
$manifest = $manifest.Replace("__IDENTITY_NAME__", $IdentityName).
    Replace("__PUBLISHER__", $Publisher).
    Replace("__PUBLISHER_DISPLAY_NAME__", $PublisherDisplayName).
    Replace("__VERSION__", $msixVersion)
if ($NoStartupTask) {
    $manifest = [regex]::Replace($manifest, '(?s)\s*<Extensions>.*?</Extensions>', '')
    Info "已去掉 startupTask（开机自启）"
}

# 无 BOM 写 XML：MakeAppx 对含 BOM 的清单偶发解析告警
$utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $stage "AppxManifest.xml"), $manifest, $utf8)

Copy-Item (Join-Path $root "packaging\msix\Assets\*") (Join-Path $stage "Assets") -Recurse -Force
Copy-Item $payload (Join-Path $stage "voxance") -Recurse -Force
$sizeMB = [math]::Round(((Get-ChildItem $stage -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Info "包目录 $stage（$sizeMB MB）"

# ---------------------------------------------------------------- 打包
Step "MakeAppx"
$outDir = Join-Path $build "msix"
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
$msix = Join-Path $outDir "voxance_${msixVersion}_${Arch}.msix"
if (Test-Path $msix) { Remove-Item $msix -Force }
& $makeappx pack /d $stage /p $msix /o
if ($LASTEXITCODE -ne 0) { throw "MakeAppx 失败" }

# ---------------------------------------------------------------- 签名
if ($SelfSign) {
    Step "自签并签名（仅本机侧载；提交商店不需要自己签）"
    if (-not $signtool) { throw "缺 signtool.exe，无法签名" }

    $thumbFile = Join-Path $outDir "dev-cert.thumbprint"
    $cert = $null
    if (Test-Path $thumbFile) {
        $thumb = (Get-Content $thumbFile -Raw).Trim()
        $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Thumbprint -eq $thumb }
    }
    if (-not $cert) {
        Info "新建开发证书（主体 $Publisher）"
        $cert = New-SelfSignedCertificate -Type Custom -Subject $Publisher -KeyUsage DigitalSignature `
            -FriendlyName "voxance dev" -CertStoreLocation "Cert:\CurrentUser\My" `
            -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
        $cert.Thumbprint | Set-Content $thumbFile
    }
    $pfx = Join-Path $outDir "dev-cert.pfx"
    $cer = Join-Path $outDir "dev-cert.cer"
    $pwd = ConvertTo-SecureString -String "voxance" -Force -AsPlainText
    Export-PfxCertificate -Cert $cert -FilePath $pfx -Password $pwd | Out-Null
    Export-Certificate -Cert $cert -FilePath $cer | Out-Null

    & $signtool sign /fd SHA256 /f $pfx /p "voxance" /td SHA256 $msix
    if ($LASTEXITCODE -ne 0) { throw "signtool 签名失败" }

    $inRoot = Get-ChildItem Cert:\LocalMachine\Root -ErrorAction SilentlyContinue |
        Where-Object { $_.Thumbprint -eq $cert.Thumbprint }
    if (-not $inRoot) {
        Warn "侧载需要这张证书在「受信任的根证书颁发机构」，否则装的时候报 0x800B0109"
        Warn "管理员 PowerShell 里跑一次："
        Warn "  Import-Certificate -FilePath `"$cer`" -CertStoreLocation Cert:\LocalMachine\Root"
    }
}

# ---------------------------------------------------------------- 装机
if ($Install) {
    Step "安装到本机"
    Add-AppxPackage -Path $msix
    Info "装好了。开始菜单搜 voxance；日志在 %LOCALAPPDATA%\voxance\logs\voxance.log"
}

# ---------------------------------------------------------------- 收尾
Step "完成"
$file = Get-Item $msix
Info "产物 $($file.FullName)"
Info "大小 $([math]::Round($file.Length / 1MB, 1)) MB"
Info ""
Info "本机侧载：加 -SelfSign -Install"
if ($IdentityName -eq "Voxance.Local" -and $Publisher -eq "CN=Voxance.Local") {
    Warn "现在用的是本机占位身份（Voxance.Local），提交商店会被判「标识不匹配」"
    Warn "把 Partner Center「应用标识」页的三个值抄进 packaging\identity.json 再出一次包："
    Warn "  { \"identity_name\": \"12345ABCDE.voxance\", \"publisher\": \"CN=...\", \"publisher_display_name\": \"zhx\" }"
}
Info "提交商店：这个 .msix 直接上传 Partner Center（它会自己重签）。"
if (-not $NoStartupTask) {
    Info "开机自启在包里是 Enabled=`"false`"，用户需要在 设置 -> 应用 -> 启动 里自己打开。"
}
