<#
  build.ps1 — คอมไพล์ + เซ็น (self-sign) + แพ็กชุดติดตั้งออฟไลน์ CRIMES AUTO ใหม่ทั้งหมด
  รันคำสั่งเดียวทุกครั้งหลังแก้โค้ด:
      powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1
  ผลลัพธ์:  dist\CRIMES_AUTO_offline.zip  (สะอาด ไม่มีข้อมูลส่วนตัว, ตัวติดตั้งเซ็นแล้ว)

  พารามิเตอร์:
    -SkipZip   สร้าง staging + เซ็น แต่ไม่ทำ zip (ไว้ทดสอบเร็ว ๆ)
#>
[CmdletBinding()]
param(
    [string]$CertSubject = "CN=CRIMES AUTO Code Signing",
    [int]$CertYears = 10,       # อายุใบรับรองเมื่อสร้างใหม่ (ปี)
    [switch]$RenewCert,         # บังคับออกใบรับรองใหม่ (ไม่ใช้ใบเดิม) — ใช้ตอนต้องการหมุนใบรับรอง
    [switch]$SkipZip
)
$ErrorActionPreference = "Stop"
$Root    = $PSScriptRoot
$Py      = Join-Path $Root "runtime\python.exe"
$BuildDir= Join-Path $Root "build"
$Stage   = Join-Path $BuildDir "CRIMES_AUTO"
$DistDir = Join-Path $Root "dist"
$DistZip = Join-Path $DistDir "CRIMES_AUTO_offline.zip"
$VersionFile = Join-Path $Root "app\VERSION"
$Version = if (Test-Path $VersionFile) { (Get-Content $VersionFile -Raw).Trim() } else { "0.0.0" }
$UpdateZip = Join-Path $DistDir ("CRIMES_AUTO_update_v{0}.zip" -f $Version)

function Info($m){ Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m)  { Write-Host "    [OK] $m" -ForegroundColor Green }
function Warn($m){ Write-Host "    [!] $m" -ForegroundColor Yellow }
function Die($m) { Write-Host "    [X] $m" -ForegroundColor Red; exit 1 }

if (-not (Test-Path $Py)) { Die "ไม่พบ runtime\python.exe ($Py) — รัน setup-runtime.ps1 ก่อน เพื่อเตรียม runtime\ + browsers\" }

# ---------- 1) คอมไพล์ตรวจโค้ด Python ทั้งหมด ----------
Info "1/8 คอมไพล์ตรวจโค้ด Python"
$pyFiles = @(
    "app\backend\config.py","app\backend\db.py","app\backend\auth.py",
    "app\backend\engine.py","app\backend\worker.py","app\backend\server.py",
    "app\desktop.py"
) | ForEach-Object { Join-Path $Root $_ }
foreach ($f in $pyFiles) { if (-not (Test-Path $f)) { Die "ไม่พบไฟล์ $f" } }
& $Py -m py_compile @pyFiles
if ($LASTEXITCODE -ne 0) { Die "คอมไพล์ไม่ผ่าน — แก้โค้ดก่อนแล้วรันใหม่" }
Ok "โค้ด Python คอมไพล์ผ่านทั้งหมด"

# ---------- 2) ตรวจ/เตรียมเบราว์เซอร์ออฟไลน์ ----------
Info "2/8 ตรวจเบราว์เซอร์ที่แถมมา (browsers\)"
$browsers = Join-Path $Root "browsers"
$chromeExe = $null
if (Test-Path $browsers) {
    $chromeExe = Get-ChildItem (Join-Path $browsers "chromium-*\chrome-win64\chrome.exe") -ErrorAction SilentlyContinue | Select-Object -First 1
}
if (-not $chromeExe) {
    Warn "ไม่พบ browsers\chromium — พยายามก๊อปจาก ms-playwright cache"
    $cache = Join-Path $env:LOCALAPPDATA "ms-playwright"
    if (-not (Test-Path $cache)) { Die "ไม่มี ms-playwright cache — รัน 'runtime\python.exe -m playwright install chromium' ก่อน" }
    New-Item -ItemType Directory -Force -Path $browsers | Out-Null
    Get-ChildItem $cache -Directory | Where-Object { $_.Name -match '^(chromium|ffmpeg|winldd)' } | ForEach-Object {
        Write-Host "    - ก๊อป $($_.Name)"
        robocopy $_.FullName (Join-Path $browsers $_.Name) /E /NFL /NDL /NJH /NJS /NP > $null
    }
    $chromeExe = Get-ChildItem (Join-Path $browsers "chromium-*\chrome-win64\chrome.exe") -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $chromeExe) { Die "ยังไม่พบ chrome.exe ใน browsers\ หลังก๊อป" }
}
Ok "พบ Chromium: $($chromeExe.FullName)"

# ---------- 3) ใบรับรอง self-signed (สร้างครั้งแรก / ใช้ซ้ำถ้ามี) ----------
Info "3/8 เตรียมใบรับรอง self-signed สำหรับเซ็นโค้ด"
$cert = $null
if (-not $RenewCert) {
    $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
            Where-Object { $_.Subject -eq $CertSubject -and $_.NotAfter -gt (Get-Date) } |
            Sort-Object NotAfter -Descending | Select-Object -First 1
}
if (-not $cert) {
    $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $CertSubject `
            -CertStoreLocation Cert:\CurrentUser\My -KeyUsage DigitalSignature `
            -KeyAlgorithm RSA -KeyLength 2048 -HashAlgorithm SHA256 -KeyExportPolicy Exportable `
            -FriendlyName "CRIMES AUTO Code Signing" -NotAfter (Get-Date).AddYears($CertYears)
    Ok ("สร้างใบรับรองใหม่ (อายุ {0} ปี, RSA2048/SHA256)  Thumbprint={1}" -f $CertYears, $cert.Thumbprint)
    if ($RenewCert) { Warn "หมุนใบรับรองใหม่ — เครื่องปลายทางต้องรัน เชื่อถือใบรับรอง.bat ใหม่เพื่อเชื่อถือใบนี้" }
} else {
    Ok "ใช้ใบรับรองเดิม  Thumbprint=$($cert.Thumbprint)"
}

# ---------- 4) สร้าง staging สะอาด (กันข้อมูลส่วนตัว) ----------
Info "4/8 สร้างชุดติดตั้งสะอาด (staging)"
if (Test-Path $BuildDir) { Remove-Item $BuildDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null
# ก๊อปทั้งหมด ยกเว้น: ข้อมูลส่วนตัว / โฟลเดอร์ build,dist / cache
$excludeDirs = @(
    (Join-Path $Root "app\backend\data"),
    (Join-Path $Root "app\backend\uploads"),
    (Join-Path $Root ".claude"),
    (Join-Path $Root ".git"),
    (Join-Path $Root ".github"),
    (Join-Path $Root "tests"),
    (Join-Path $Root ".venv"),
    $BuildDir, $DistDir
)
# กันไฟล์ฝั่งผู้พัฒนา/สร้างชุด ไม่ให้หลุดเข้าชุดแจกจ่าย (build.ps1, build-update.ps1, ชุดทดสอบ ฯลฯ)
robocopy $Root $Stage /E /XD @excludeDirs "__pycache__" ".pytest_cache" /XF "*.pyc" "build.ps1" "build-update.ps1" "setup-runtime.ps1" "สร้างชุดติดตั้ง.bat" "ติดตั้งลงเครื่อง.bat" "ติดตั้งลงเครื่อง.ps1" "requirements-dev.txt" "pytest.ini" /NFL /NDL /NJH /NJS /NP > $null
if ($LASTEXITCODE -ge 8) { Die "ก๊อปไฟล์ staging ล้มเหลว (robocopy code $LASTEXITCODE)" }
# build.ps1 เป็นเครื่องมือฝั่งผู้สร้าง ไม่ต้องแจกจ่าย (กันไว้อีกชั้น)
Remove-Item (Join-Path $Stage "build.ps1") -Force -ErrorAction SilentlyContinue
Ok "staging: $Stage"

# ---------- 5) เซ็นตัวติดตั้ง/ตัวอัปเดต + ส่งออกใบรับรองสาธารณะ ----------
Info "5/8 เซ็นโค้ด Install.ps1 + Update.ps1 (self-sign) + ส่งออกใบรับรอง"
foreach ($name in 'Install.ps1','Update.ps1') {
    $ps1 = Join-Path $Stage $name
    if (-not (Test-Path $ps1)) { Die "ไม่พบ $name ใน staging" }
    Set-AuthenticodeSignature -FilePath $ps1 -Certificate $cert -HashAlgorithm SHA256 | Out-Null
    $sig = Get-AuthenticodeSignature -FilePath $ps1
    $signedByUs = $sig.SignerCertificate -and ($sig.SignerCertificate.Thumbprint -eq $cert.Thumbprint)
    if (-not $signedByUs) { Die "เซ็น $name ไม่สำเร็จ: $($sig.Status) - $($sig.StatusMessage)" }
    if ($sig.Status -eq 'Valid') { Ok "เซ็น $name สำเร็จ (Valid)" }
    else { Ok "เซ็น $name แล้ว (ลายเซ็นฝังในไฟล์; สถานะเครื่องนี้: $($sig.Status) ปกติของ self-signed)" }
}
$cerPath = Join-Path $Stage "CRIMES-AUTO-cert.cer"
Export-Certificate -Cert $cert -FilePath $cerPath -Type CERT | Out-Null
Ok "ส่งออกใบรับรองสาธารณะ: CRIMES-AUTO-cert.cer"

# ---------- 6) แพ็กเป็น zip ----------
if ($SkipZip) {
    Write-Host ""
    Write-Host "เสร็จ (ข้าม zip) — staging พร้อมที่: $Stage" -ForegroundColor Green
    return
}
Info "6/8 บีบชุดติดตั้งเต็ม (offline) เป็น zip"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
if (Test-Path $DistZip) { Remove-Item $DistZip -Force }
Push-Location $BuildDir
& "$env:SystemRoot\System32\tar.exe" -a -c -f $DistZip "CRIMES_AUTO"
$tarRc = $LASTEXITCODE
Pop-Location
if ($tarRc -ne 0 -or -not (Test-Path $DistZip)) { Die "สร้าง zip ไม่สำเร็จ (tar code $tarRc)" }
$fullMb = (Get-Item $DistZip).Length / 1MB
Ok ("ชุดติดตั้งเต็ม: {0} ({1:N0} MB)" -f (Split-Path $DistZip -Leaf), $fullMb)

# ---------- 7) แพ็กชุดอัปเดต (โค้ดอย่างเดียว — ไฟล์เล็ก) ----------
Info "7/8 บีบชุดอัปเดต (เฉพาะโค้ด app\ + ตัวอัปเดตที่เซ็นแล้ว)"
$UpStage = Join-Path $BuildDir "update\CRIMES_AUTO_update"
New-Item -ItemType Directory -Force -Path $UpStage | Out-Null
# app\ สะอาด (จาก staging เต็มซึ่งกันข้อมูลส่วนตัวออกแล้ว) + ไฟล์ตัวอัปเดตที่เซ็นแล้ว + ใบรับรอง
robocopy (Join-Path $Stage "app") (Join-Path $UpStage "app") /E /XD "__pycache__" /XF "*.pyc" /NFL /NDL /NJH /NJS /NP > $null
if ($LASTEXITCODE -ge 8) { Die "ก๊อป app\ เข้า staging อัปเดตล้มเหลว" }
foreach ($f in 'Update.ps1','อัปเดต.bat','CRIMES-AUTO-cert.cer','เชื่อถือใบรับรอง.bat') {
    $srcF = Join-Path $Stage $f
    if (Test-Path $srcF) { Copy-Item $srcF (Join-Path $UpStage $f) -Force }
}
if (Test-Path $UpdateZip) { Remove-Item $UpdateZip -Force }
Push-Location (Split-Path $UpStage)   # = build\update
& "$env:SystemRoot\System32\tar.exe" -a -c -f $UpdateZip "CRIMES_AUTO_update"
$upRc = $LASTEXITCODE
Pop-Location
if ($upRc -ne 0 -or -not (Test-Path $UpdateZip)) { Die "สร้างชุดอัปเดตไม่สำเร็จ (tar code $upRc)" }
$upMb = (Get-Item $UpdateZip).Length / 1MB
Ok ("ชุดอัปเดต: {0} ({1:N1} MB)" -f (Split-Path $UpdateZip -Leaf), $upMb)

# ---------- 8) สร้าง update-manifest.json อัตโนมัติ (พร้อมก๊อปไปวางใน repo C-auto-updates) ----------
Info "8/8 สร้าง update-manifest.json (เติม version/url/sha256 ให้อัตโนมัติ)"
$sha256 = (Get-FileHash -Algorithm SHA256 -Path $UpdateZip).Hash.ToLower()
$RepoOwner = "bng1689-dev"; $UpdatesRepo = "C-auto-updates"
$RawBase = "https://raw.githubusercontent.com/$RepoOwner/$UpdatesRepo/main"
$ZipUrl = "$RawBase/CRIMES_AUTO_update_v$Version.zip"
$ManifestUrl = "$RawBase/update-manifest.json"
# คง notes เดิมจาก update-manifest.json ในรากรีโป (ถ้ามี) ไม่งั้นใส่ข้อความเริ่มต้น
$notes = ""
$repoManifest = Join-Path $Root "update-manifest.json"
if (Test-Path $repoManifest) {
    try { $notes = (Get-Content $repoManifest -Raw -Encoding UTF8 | ConvertFrom-Json).notes } catch { $notes = "" }
}
if ([string]::IsNullOrWhiteSpace($notes)) { $notes = "เวอร์ชัน $Version" }
$notesEsc = ($notes -replace '\\','\\') -replace '"','\"'
$manifestJson = @"
{
  "version": "$Version",
  "url": "$ZipUrl",
  "sha256": "$sha256",
  "notes": "$notesEsc"
}
"@
$outManifest = Join-Path $DistDir "update-manifest.json"
# UTF-8 "ไม่มี BOM" — ฝั่งแอปอ่านด้วย json.loads(decode utf-8) ถ้ามี BOM จะ parse พัง
[System.IO.File]::WriteAllText($outManifest, $manifestJson, (New-Object System.Text.UTF8Encoding($false)))
Ok "manifest: $outManifest  (SHA-256 = $sha256)"

Write-Host ""
Write-Host "========================================================" -ForegroundColor Green
Write-Host ("  BUILD สำเร็จ!  เวอร์ชัน {0}" -f $Version) -ForegroundColor Green
Write-Host ("  ชุดติดตั้งเต็ม : {0}  ({1:N0} MB)" -f (Split-Path $DistZip -Leaf), $fullMb) -ForegroundColor Green
Write-Host ("  ชุดอัปเดต      : {0}  ({1:N1} MB)" -f (Split-Path $UpdateZip -Leaf), $upMb) -ForegroundColor Green
Write-Host ("  manifest       : update-manifest.json  (sha256 เติมให้แล้ว)") -ForegroundColor Green
Write-Host "  ลายเซ็น        : self-signed ($CertSubject)" -ForegroundColor Green
Write-Host "  ที่เก็บ         : $DistDir" -ForegroundColor Green
Write-Host "========================================================" -ForegroundColor Green
Write-Host "  * ติดตั้งครั้งแรก -> แจก CRIMES_AUTO_offline.zip" -ForegroundColor DarkGray
Write-Host "  * อัปเดตภายหลัง  -> อัป CRIMES_AUTO_update_vX.zip + update-manifest.json ขึ้น repo $RepoOwner/$UpdatesRepo" -ForegroundColor DarkGray
Write-Host ("  * เครื่องลูกตรวจอัปเดตจาก: {0}" -f $ManifestUrl) -ForegroundColor DarkGray
