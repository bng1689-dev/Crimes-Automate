<#
  Install.ps1 — ตัวติดตั้ง CRIMES AUTO (ออฟไลน์ 100%)
  ไฟล์นี้ถูกเซ็นด้วยใบรับรอง self-signed โดย build.ps1
  เรียกใช้ผ่าน ติดตั้ง.bat (ดับเบิลคลิก)
#>
$ErrorActionPreference = "Stop"
$Src = $PSScriptRoot

$verFile = Join-Path $Src "app\VERSION"
$ver = if (Test-Path $verFile) { (Get-Content $verFile -Raw).Trim() } else { "" }
Write-Host ""
Write-Host "============================================"
Write-Host "   ติดตั้ง CRIMES AUTO  (ระบบค้นประวัติอัตโนมัติ)"
if ($ver) { Write-Host ("   เวอร์ชัน: {0}" -f $ver) }
Write-Host "============================================"
Write-Host ""

# ---- ตรวจว่าเป็นชุดติดตั้งเต็ม (offline) จริง — ต้องมี runtime\ (Python ในตัว) ----
# กันกรณีผู้ใช้โหลด "ซอร์สโค้ด" จาก GitHub (ไม่มี runtime\ / browsers\) มาติดตั้งตรง ๆ
if (-not (Test-Path (Join-Path $Src "runtime\python.exe"))) {
    Write-Host "[X] นี่ไม่ใช่ชุดติดตั้งเต็ม (offline package) — ไม่พบ runtime\ (Python ในตัว)" -ForegroundColor Red
    Write-Host "    ไฟล์ที่คุณมีคือ 'ซอร์สโค้ด' จาก GitHub ซึ่งยังไม่มี runtime และ browsers ที่แถมมา" -ForegroundColor Yellow
    Write-Host "    จึงใช้ติดตั้งตรง ๆ ไม่ได้" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "    วิธีที่ถูกต้อง (บนเครื่องที่ต่ออินเทอร์เน็ต):" -ForegroundColor Cyan
    Write-Host "      1) ดับเบิลคลิก  สร้างชุดติดตั้ง.bat  (เตรียม runtime + สร้าง zip ให้อัตโนมัติ)" -ForegroundColor Cyan
    Write-Host "      2) แตกไฟล์ dist\CRIMES_AUTO_offline.zip ที่ได้ แล้วดับเบิลคลิก ติดตั้ง.bat ในนั้น" -ForegroundColor Cyan
    Write-Host ""
    Read-Host "กด Enter เพื่อปิด"
    exit 1
}

# ---- ตรวจรหัสติดตั้ง (พิมพ์แล้วไม่แสดงบนหน้าจอ) ----
$sec = Read-Host ">> รหัสติดตั้ง" -AsSecureString
$code = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
          [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
if ($code -cne 'SuperGame') {
    Write-Host ""
    Write-Host "[X] รหัสไม่ถูกต้อง ยกเลิกการติดตั้ง" -ForegroundColor Red
    Read-Host "กด Enter เพื่อปิด"
    exit 1
}

$Install = Join-Path $env:LOCALAPPDATA "CRIMES-AUTO"
Write-Host ""
Write-Host "กำลังติดตั้งไปที่: $Install"
if (Test-Path $Install) { Remove-Item $Install -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Install | Out-Null

# ---- ก๊อปไฟล์โปรแกรม + runtime + เบราว์เซอร์ที่แถมมา (ออฟไลน์) ----
foreach ($d in 'app','runtime','browsers') {
    $from = Join-Path $Src $d
    if (Test-Path $from) {
        Write-Host "  - ก๊อป $d ..."
        robocopy $from (Join-Path $Install $d) /E /NFL /NDL /NJH /NJS /NP > $null
    }
}
Copy-Item (Join-Path $Src "icon.ico") (Join-Path $Install "icon.ico") -Force -ErrorAction SilentlyContinue

# ---- ถ้าไม่มีเบราว์เซอร์แถมมา ค่อยลองดาวน์โหลด (ต้องต่อเน็ต) ----
if (-not (Test-Path (Join-Path $Install "browsers"))) {
    $pyExe = Join-Path $Install "runtime\python.exe"
    if (Test-Path $pyExe) {
        Write-Host "  - ไม่พบ browsers ในชุดติดตั้ง — ลองดาวน์โหลด Chromium (ต้องต่อเน็ต)..."
        & $pyExe -m playwright install chromium
    } else {
        Write-Host "  [!] ไม่พบทั้ง browsers และ runtime\python.exe — ข้ามการดาวน์โหลด (ชุดติดตั้งไม่ครบ)" -ForegroundColor Yellow
    }
}

# ---- สร้างไอคอนบนเดสก์ท็อป ----
Write-Host "  - สร้างไอคอนบนเดสก์ท็อป..."
$ws  = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) "CRIMES AUTO.lnk"))
$lnk.TargetPath       = Join-Path $Install "runtime\pythonw.exe"
$lnk.Arguments        = '"' + (Join-Path $Install "app\desktop.py") + '"'
$lnk.WorkingDirectory = Join-Path $Install "app"
$lnk.IconLocation     = Join-Path $Install "icon.ico"
$lnk.Save()

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "   [OK] ติดตั้งสำเร็จ!" -ForegroundColor Green
Write-Host '   ดับเบิลคลิกไอคอน "CRIMES AUTO" บนเดสก์ท็อปเพื่อเปิดโปรแกรม' -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Read-Host "กด Enter เพื่อปิด"
