<#
  ติดตั้งลงเครื่อง.ps1 — ติดตั้ง CRIMES AUTO ลงโฟลเดอร์ปลายทางโดยตรง (พร้อมใช้งานทันที)

  ต่างจาก build.ps1 ตรงที่ "ไม่ทำ zip" — ก๊อปโปรแกรม + runtime + browsers
  ไปวางที่ปลายทาง (ค่าเริ่มต้น C:\Crimes-Automate) แล้วสร้างไอคอนบนเดสก์ท็อป
  ได้โฟลเดอร์ที่ "เปิดใช้ได้เลย" ไม่ต้องแตก zip / ไม่ต้องใส่รหัสติดตั้ง

  รัน:  powershell -NoProfile -ExecutionPolicy Bypass -File ติดตั้งลงเครื่อง.ps1
  หรือปลายทางอื่น:  ... -File ติดตั้งลงเครื่อง.ps1 -Dest "D:\CRIMES"

  พารามิเตอร์:
    -Dest      โฟลเดอร์ปลายทาง (ค่าเริ่มต้น C:\Crimes-Automate)
    -NoShortcut  ไม่ต้องสร้างไอคอนบนเดสก์ท็อป
#>
[CmdletBinding()]
param(
    [string]$Dest = "C:\Crimes-Automate",
    [switch]$NoShortcut
)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot

function Info($m){ Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m)  { Write-Host "    [OK] $m" -ForegroundColor Green }
function Warn($m){ Write-Host "    [!] $m" -ForegroundColor Yellow }
function Die($m) { Write-Host "    [X] $m" -ForegroundColor Red; Read-Host "กด Enter เพื่อปิด"; exit 1 }

$verFile = Join-Path $Root "app\VERSION"
$ver = if (Test-Path $verFile) { (Get-Content $verFile -Raw).Trim() } else { "" }
Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "   ติดตั้ง CRIMES AUTO ลงเครื่อง (พร้อมใช้งาน)" -ForegroundColor Cyan
if ($ver) { Write-Host ("   เวอร์ชัน: {0}" -f $ver) -ForegroundColor Cyan }
Write-Host ("   ปลายทาง: {0}" -f $Dest) -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# ---- 1) ตรวจ/เตรียม runtime\ + browsers\ (ถ้ายังไม่มี ให้รัน setup-runtime.ps1) ----
$runtime  = Join-Path $Root "runtime\python.exe"
$browsers = Join-Path $Root "browsers"
$hasChrome = Test-Path (Join-Path $browsers "chromium-*")
if (-not (Test-Path $runtime) -or -not $hasChrome) {
    Info "ยังไม่มี runtime\ หรือ browsers\ — เตรียมให้อัตโนมัติ (ต้องต่อเน็ต ครั้งแรกใช้เวลาหลายนาที)"
    $setup = Join-Path $Root "setup-runtime.ps1"
    if (-not (Test-Path $setup)) { Die "ไม่พบ setup-runtime.ps1 — เตรียม runtime ไม่ได้" }
    & powershell -NoProfile -ExecutionPolicy Bypass -File $setup
    if ($LASTEXITCODE -ne 0) { Die "เตรียม runtime/browsers ไม่สำเร็จ — ดูข้อความด้านบน" }
    if (-not (Test-Path $runtime)) { Die "ยังไม่พบ runtime\python.exe หลังเตรียม" }
    Ok "เตรียม runtime + browsers เรียบร้อย"
} else {
    Ok "พบ runtime\ + browsers\ อยู่แล้ว"
}

# ---- 2) คอมไพล์ตรวจโค้ด Python (กันไฟล์เสียก่อนติดตั้ง) ----
Info "ตรวจโค้ด Python"
$pyFiles = @(
    "app\backend\config.py","app\backend\db.py","app\backend\auth.py",
    "app\backend\engine.py","app\backend\worker.py","app\backend\server.py",
    "app\desktop.py"
) | ForEach-Object { Join-Path $Root $_ }
& (Join-Path $Root "runtime\python.exe") -m py_compile @pyFiles
if ($LASTEXITCODE -ne 0) { Die "โค้ด Python คอมไพล์ไม่ผ่าน — แก้ก่อนแล้วรันใหม่" }
Ok "โค้ดผ่าน"

# ---- 3) ก๊อปโปรแกรม + runtime + browsers ไปปลายทาง ----
Info "ติดตั้งไปที่: $Dest"
if (Test-Path $Dest) {
    # เก็บข้อมูลผู้ใช้เดิมไว้ (app\backend\data) ถ้ามี — ติดตั้งทับได้โดยไม่หายข้อมูล
    $keep = Join-Path $Dest "app\backend\data"
    $tmpKeep = $null
    if (Test-Path $keep) {
        $tmpKeep = Join-Path $env:TEMP ("crimes_keepdata_" + [Guid]::NewGuid().ToString("N").Substring(0,8))
        Warn "พบข้อมูลเดิมที่ปลายทาง — สำรองไว้ชั่วคราวเพื่อไม่ให้หาย"
        robocopy $keep $tmpKeep /E /NFL /NDL /NJH /NJS /NP > $null
    }
    Warn "ลบของเดิมที่ปลายทางก่อนติดตั้งใหม่"
    Remove-Item $Dest -Recurse -Force
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    if ($tmpKeep) {
        New-Item -ItemType Directory -Force -Path $keep | Out-Null
        robocopy $tmpKeep $keep /E /NFL /NDL /NJH /NJS /NP > $null
        Remove-Item $tmpKeep -Recurse -Force -ErrorAction SilentlyContinue
        Ok "คืนข้อมูลเดิมกลับแล้ว"
    }
} else {
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
}

foreach ($d in 'app','runtime','browsers') {
    $from = Join-Path $Root $d
    if (Test-Path $from) {
        Write-Host "  - ก๊อป $d ..."
        # ไม่ทับ app\backend\data ที่คืนไว้ (robocopy /XD กันข้อมูลผู้ใช้)
        if ($d -eq 'app') {
            robocopy $from (Join-Path $Dest $d) /E /XD "__pycache__" /XF "*.pyc" /NFL /NDL /NJH /NJS /NP > $null
        } else {
            robocopy $from (Join-Path $Dest $d) /E /NFL /NDL /NJH /NJS /NP > $null
        }
        if ($LASTEXITCODE -ge 8) { Die "ก๊อป $d ล้มเหลว (robocopy code $LASTEXITCODE)" }
    } else {
        Die "ไม่พบโฟลเดอร์ $d ที่ต้นทาง"
    }
}
Copy-Item (Join-Path $Root "icon.ico") (Join-Path $Dest "icon.ico") -Force -ErrorAction SilentlyContinue
Ok "ก๊อปไฟล์ครบ"

# ---- 4) สร้างไอคอนบนเดสก์ท็อป (ชี้ไปที่ปลายทางโดยตรง) ----
if (-not $NoShortcut) {
    Info "สร้างไอคอนบนเดสก์ท็อป"
    $pyw = Join-Path $Dest "runtime\pythonw.exe"
    $ico = Join-Path $Dest "icon.ico"
    $ws  = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) "CRIMES AUTO.lnk"))
    $lnk.TargetPath       = $pyw
    $lnk.Arguments        = '"' + (Join-Path $Dest "app\desktop.py") + '"'
    $lnk.WorkingDirectory = Join-Path $Dest "app"
    if (Test-Path $ico) { $lnk.IconLocation = $ico }
    $lnk.Save()
    Ok "สร้างไอคอน 'CRIMES AUTO' บนเดสก์ท็อปแล้ว"
}

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "   [OK] ติดตั้งสำเร็จ!" -ForegroundColor Green
Write-Host ("   โปรแกรมอยู่ที่: {0}" -f $Dest) -ForegroundColor Green
Write-Host '   ดับเบิลคลิกไอคอน "CRIMES AUTO" บนเดสก์ท็อปเพื่อเปิด' -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Read-Host "กด Enter เพื่อปิด"
