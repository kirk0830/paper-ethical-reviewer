# 一键构建 paper-ethical-reviewer 桌面安装包（CLI sidecar + Tauri NSIS）
# 用法：在仓库根目录或任意位置执行
#   powershell -ExecutionPolicy Bypass -File scripts\build-desktop.ps1
# 仅验证占用预检（不执行构建）：
#   powershell -ExecutionPolicy Bypass -File scripts\build-desktop.ps1 -PrecheckOnly
# 说明：不运行安装程序；不写入任何密钥。产物位于
#   desktop\src-tauri\target\release\bundle\nsis\*.exe

param([switch]$PrecheckOnly)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# 检测 dev server / node / esbuild 是否占用 desktop\node_modules（端口 1420 监听或相关进程）
function Get-DesktopDependencyOccupancy {
    param([int]$Port = 1420)
    $reasons = @()
    if (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue) {
        $listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
        foreach ($c in $listeners) {
            $reasons += "端口 $Port 被 PID $($c.OwningProcess) 监听（dev server 可能正在运行）"
        }
    } else {
        $pattern = "^\s*TCP\s+\S+:$Port\s+\S+\s+LISTENING\s+(\d+)\s*$"
        foreach ($m in @(netstat -ano | Select-String -Pattern $pattern)) {
            $reasons += "端口 $Port 被 PID $($m.Matches[0].Groups[1].Value) 监听（dev server 可能正在运行）"
        }
    }
    $DesktopModules = Join-Path $Root "desktop\node_modules"
    $PathPattern = [regex]::Escape($DesktopModules)
    $procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -in @("node.exe", "esbuild.exe") })
    foreach ($p in $procs) {
        $cmd = [string]$p.CommandLine
        if (-not $cmd) { continue }
        if ($cmd -match $PathPattern) {
            $reasons += "进程 $($p.Name) (PID $($p.ProcessId)) 占用 desktop\node_modules：$cmd"
        }
    }
    return $reasons
}

function Assert-DesktopDependenciesFree {
    $occupied = @(Get-DesktopDependencyOccupancy -Port 1420)
    if ($occupied.Count -eq 0) { return }
    $detail = ($occupied | ForEach-Object { "  - $_" }) -join "`n"
    throw ("检测到 dev server / node 进程占用 desktop\node_modules：`n$detail`n" +
        "请先停止正在运行的 vite / tauri dev server（关闭对应终端或页面）后重试；" +
        "本次未执行 npm ci，避免 node_modules 被中途破坏。")
}

if ($PrecheckOnly) {
    Assert-DesktopDependenciesFree
    Write-Host "占用预检通过：端口 1420 空闲，未发现占用 desktop\node_modules 的 node/esbuild 进程"
    exit 0
}

# 1. 桌面工具链环境（TASK-010 安装在仓库 .toolchains/）
$env:RUSTUP_HOME = Join-Path $Root ".toolchains\rustup"
$env:CARGO_HOME = Join-Path $Root ".toolchains\cargo"
$NodeDir = Get-ChildItem -Path (Join-Path $Root ".toolchains\node") `
    -Directory -Filter "node-v*-win-x64" -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $NodeDir) {
    throw "未找到 .toolchains/node/node-v*-win-x64，请先按 docs/guide/build.md 安装工具链"
}
$CargoBin = Join-Path $env:CARGO_HOME "bin"
$env:PATH = "$($NodeDir.FullName);$CargoBin;$env:PATH"
Write-Host "Node: $($NodeDir.FullName)"
Write-Host "CARGO_HOME: $env:CARGO_HOME"

# 2. 同步 pixi 环境（含 PyInstaller）
pixi install
if ($LASTEXITCODE -ne 0) { throw "pixi install 失败" }

# 3. PyInstaller 打包 CLI 为单文件 exe
Remove-Item -Force -ErrorAction SilentlyContinue `
    (Join-Path $Root "dist\paper-review.exe")
pixi run pyinstaller scripts/paper-review.spec --noconfirm `
    --distpath dist --workpath scratch/pyinstaller
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败" }

$CliExe = Join-Path $Root "dist\paper-review.exe"
if (-not (Test-Path $CliExe)) { throw "未找到 $CliExe" }
Write-Host "CLI exe: $CliExe"

# 4. 放置 sidecar（Tauri 按 target triple 命名，安装后剥离为 paper-review.exe）
$BinariesDir = Join-Path $Root "desktop\src-tauri\binaries"
New-Item -ItemType Directory -Force -Path $BinariesDir | Out-Null
$Sidecar = Join-Path $BinariesDir `
    "paper-review-x86_64-pc-windows-msvc.exe"
Copy-Item -Force $CliExe $Sidecar
Write-Host "Sidecar: $Sidecar"

# 5. 前端依赖与 Tauri NSIS 构建
Set-Location (Join-Path $Root "desktop")
$LockFile = Join-Path (Get-Location) "package-lock.json"
Assert-DesktopDependenciesFree
if (Test-Path $LockFile) {
    npm ci
    if ($LASTEXITCODE -ne 0) {
        Write-Host "提示：npm ci 失败，desktop\node_modules 可能已损坏。请删除 desktop\node_modules 后重试，或改用 npm install。" -ForegroundColor Yellow
        throw "npm 依赖安装失败"
    }
} else {
    npm install
    if ($LASTEXITCODE -ne 0) { throw "npm 依赖安装失败" }
}
npm run tauri build
if ($LASTEXITCODE -ne 0) { throw "Tauri 构建失败" }

# 6. 输出 NSIS 安装包路径
$NsisDir = Join-Path $Root "desktop\src-tauri\target\release\bundle\nsis"
Get-ChildItem -Path $NsisDir -Filter "*.exe" | ForEach-Object {
    Write-Host "NSIS 安装包: $($_.FullName) ($([math]::Round($_.Length / 1MB, 2)) MB)"
}
Set-Location $Root
