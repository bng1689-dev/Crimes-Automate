<#
  setup-runtime.ps1 — เตรียม runtime\ (Python ในตัว) + browsers\ (Chromium) จากศูนย์

  ใช้ครั้งแรกบนเครื่อง Windows ที่ "ต่ออินเทอร์เน็ต" ก่อนรัน build.ps1 ครั้งแรก
  (โฟลเดอร์ runtime\ และ browsers\ ไม่ได้เก็บใน GitHub เพราะขนาดใหญ่ ~600MB —
   ซอร์สที่โหลดจาก GitHub จึงยังติดตั้งตรง ๆ ไม่ได้ ต้องเตรียม 2 โฟลเดอร์นี้ก่อน)

  รัน:  powershell -NoProfile -ExecutionPolicy Bypass -File setup-runtime.ps1

  ผลลัพธ์:
    runtime\python.exe + runtime\pythonw.exe + ไลบรารีครบ
      (flask, waitress, pywebview, pythonnet, playwright, openpyxl)
    browsers\chromium-*\...\chrome.exe

  จากนั้นรัน  build.ps1  เพื่อสร้าง  dist\CRIMES_AUTO_offline.zip  ได้เลย
#>
[CmdletBinding()]
param(
    [string]$PyVersion = "3.11.9",   # เวอร์ชัน Python (embeddable) ที่จะใช้ทำ runtime
    [switch]$Force                    # สร้างใหม่ทับ runtime\ / browsers\ เดิม
)
$ErrorActionPreference = "Stop"
$Root     = $PSScriptRoot
$Runtime  = Join-Path $Root "runtime"
$Browsers = Join-Path $Root "browsers"
$Tmp      = Join-Path $env:TEMP ("crimes_setup_" + [Guid]::NewGuid().ToString("N").Substring(0,8))

function Info($m){ Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m)  { Write-Host "    [OK] $m" -ForegroundColor Green }
function Warn($m){ Write-Host "    [!] $m" -ForegroundColor Yellow }
function Die($m) { Write-Host "    [X] $m" -ForegroundColor Red; exit 1 }

if (-not [Environment]::Is64BitOperatingSystem) { Die "รองรับเฉพาะ Windows 64-bit" }
New-Item -ItemType Directory -Force -Path $Tmp | Out-Null

# ================= runtime\ (Python ในตัว) =================
if ((Test-Path (Join-Path $Runtime "python.exe")) -and -not $Force) {
    Warn "มี runtime\python.exe อยู่แล้ว — ข้ามการสร้าง (ใช้ -Force เพื่อสร้างใหม่ทับ)"
} else {
    if (Test-Path $Runtime) { Remove-Item $Runtime -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $Runtime | Out-Null

    Info "1/5 ดาวน์โหลด Python $PyVersion (embeddable, 64-bit)"
    $pyZip = Join-Path $Tmp "python-embed.zip"
    $pyUrl = "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip"
    Invoke-WebRequest -Uri $pyUrl -OutFile $pyZip -UseBasicParsing
    Expand-Archive -Path $pyZip -DestinationPath $Runtime -Force
    if (-not (Test-Path (Join-Path $Runtime "python.exe"))) { Die "แตกไฟล์ Python ไม่สำเร็จ (ไม่พบ python.exe)" }
    if (-not (Test-Path (Join-Path $Runtime "pythonw.exe"))) { Warn "ไม่พบ pythonw.exe (ตัวเปิดแบบไม่มีคอนโซล) — ตรวจเวอร์ชัน embeddable" }
    Ok "Python พร้อมที่ $Runtime"

    Info "2/5 เปิดใช้ site-packages (แก้ไฟล์ ._pth)"
    $pth = Get-ChildItem (Join-Path $Runtime "python*._pth") -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pth) {
        (Get-Content $pth.FullName) -replace '^\s*#\s*import\s+site', 'import site' | Set-Content $pth.FullName -Encoding ascii
        Ok "แก้ $($pth.Name) แล้ว"
    } else { Warn "ไม่พบไฟล์ python*._pth — อาจต้องเปิด import site เอง" }

    Info "3/5 ติดตั้ง pip"
    $getPip = Join-Path $Tmp "get-pip.py"
    Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getPip -UseBasicParsing
    & (Join-Path $Runtime "python.exe") $getPip --no-warn-script-location
    if ($LASTEXITCODE -ne 0) { Die "ติดตั้ง pip ไม่สำเร็จ" }
    Ok "pip พร้อม"

    Info "4/5 ติดตั้งไลบรารี (flask, waitress, pywebview, pythonnet, playwright, openpyxl)"
    $py  = Join-Path $Runtime "python.exe"
    $req = Join-Path $Root "app\requirements.txt"
    & $py -m pip install --no-warn-script-location --upgrade pip
    if (Test-Path $req) {
        & $py -m pip install --no-warn-script-location -r $req
    } else {
        & $py -m pip install --no-warn-script-location flask waitress pywebview pythonnet playwright openpyxl
    }
    if ($LASTEXITCODE -ne 0) { Die "ติดตั้งไลบรารีไม่สำเร็จ" }
    Ok "ไลบรารีครบ"
}

# ================= browsers\ (Chromium สำหรับ Playwright) =================
$chrome = Get-ChildItem (Join-Path $Browsers "chromium-*\*\chrome.exe") -ErrorAction SilentlyContinue | Select-Object -First 1
if ($chrome -and -not $Force) {
    Warn "มี Chromium ใน browsers\ อยู่แล้ว — ข้าม (ใช้ -Force เพื่อโหลดใหม่)"
} else {
    Info "5/5 ดาวน์โหลด Chromium ลง browsers\ (ผ่าน Playwright)"
    if (Test-Path $Browsers) { Remove-Item $Browsers -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $Browsers | Out-Null
    $env:PLAYWRIGHT_BROWSERS_PATH = $Browsers
    & (Join-Path $Runtime "python.exe") -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { Die "ติดตั้ง Chromium ไม่สำเร็จ (ตรวจการต่อเน็ต)" }
    $chrome = Get-ChildItem (Join-Path $Browsers "chromium-*\*\chrome.exe") -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $chrome) { Die "ติดตั้ง Chromium แล้วแต่ไม่พบ chrome.exe ใน browsers\" }
    Ok "Chromium พร้อม: $($chrome.FullName)"
}

# ================= ตรวจผล =================
Remove-Item $Tmp -Recurse -Force -ErrorAction SilentlyContinue
Info "ตรวจสอบ import หลัก"
& (Join-Path $Runtime "python.exe") -c "import flask, waitress, openpyxl, playwright; print('core imports OK')"
if ($LASTEXITCODE -ne 0) { Die "ตรวจ import หลักไม่ผ่าน — ไลบรารีอาจติดตั้งไม่ครบ" }

Write-Host ""
Write-Host "========================================================" -ForegroundColor Green
Write-Host "  เตรียม runtime + browsers สำเร็จ!" -ForegroundColor Green
Write-Host ("  runtime : {0}" -f $Runtime) -ForegroundColor Green
Write-Host ("  browsers: {0}" -f $Browsers) -ForegroundColor Green
Write-Host "" -ForegroundColor Green
Write-Host "  ขั้นต่อไป: รัน build.ps1 เพื่อสร้าง dist\CRIMES_AUTO_offline.zip" -ForegroundColor Green
Write-Host "     powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1" -ForegroundColor DarkGray
Write-Host "========================================================" -ForegroundColor Green
