<#
  build-update.ps1 — สร้าง "ชุดอัปเดต" (โค้ด app\ อย่างเดียว) พร้อม "เซ็นลายเซ็น" self-signed
  ใช้เมื่อออกเวอร์ชันใหม่แต่ยังไม่ต้องทำชุดติดตั้งเต็ม (offline 236MB)

  รันคำสั่งเดียวบนเครื่อง Windows ที่มีซอร์สโค้ด:
      powershell -NoProfile -ExecutionPolicy Bypass -File build-update.ps1

  ผลลัพธ์:  dist\CRIMES_AUTO_update_v<เวอร์ชัน>.zip  (เซ็นแล้วด้วยใบรับรองเดิมของเครื่องนี้)
  จากนั้นอัปไฟล์ .zip นี้ขึ้น URL ในช่อง "url" ของ update-manifest.json

  หมายเหตุ:
   - ใช้ใบรับรองเดิม (CN=CRIMES AUTO Code Signing) จาก Cert:\CurrentUser\My ถ้ามี — เหมือน build.ps1
     จึงเป็น "ลายเซ็นเดียวกัน" กับที่เครื่องปลายทางเคยติดตั้งเชื่อถือไว้แล้ว
   - ถ้ายังไม่มีใบรับรอง จะสร้างใหม่ให้ (อายุ 5 ปี) — เครื่องปลายทางต้องรัน เชื่อถือใบรับรอง.bat ใหม่
   - สคริปต์นี้ "ไม่แตะ" ไฟล์ Update.ps1 ต้นฉบับในรีโป (เซ็นเฉพาะสำเนาใน staging)
#>
[CmdletBinding()]
param(
    [string]$CertSubject = "CN=CRIMES AUTO Code Signing",
    [int]$CertYears = 10,       # อายุใบรับรองเมื่อสร้างใหม่ (ปี)
    [switch]$RenewCert          # บังคับออกใบรับรองใหม่ (ไม่ใช้ใบเดิม) — ใช้ตอนต้องการหมุนใบรับรอง
)
$ErrorActionPreference = "Stop"
$Root        = $PSScriptRoot
$BuildDir    = Join-Path $Root "build"
$DistDir     = Join-Path $Root "dist"
$AppSrc      = Join-Path $Root "app"
$VersionFile = Join-Path $Root "app\VERSION"
$Version     = if (Test-Path $VersionFile) { (Get-Content $VersionFile -Raw).Trim() } else { "0.0.0" }
$UpStage     = Join-Path $BuildDir "update\CRIMES_AUTO_update"
$UpdateZip   = Join-Path $DistDir ("CRIMES_AUTO_update_v{0}.zip" -f $Version)

function Info($m){ Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m)  { Write-Host "    [OK] $m" -ForegroundColor Green }
function Warn($m){ Write-Host "    [!] $m" -ForegroundColor Yellow }
function Die($m) { Write-Host "    [X] $m" -ForegroundColor Red; exit 1 }

if (-not (Test-Path $AppSrc)) { Die "ไม่พบโฟลเดอร์ app\ ($AppSrc)" }
Info ("สร้างชุดอัปเดตเวอร์ชัน {0}" -f $Version)

# ---------- 1) คอมไพล์ตรวจโค้ด Python (ถ้ามี runtime ในเครื่อง) ----------
$Py = Join-Path $Root "runtime\python.exe"
if (Test-Path $Py) {
    Info "1/6 คอมไพล์ตรวจโค้ด Python"
    $pyFiles = @(
        "app\backend\config.py","app\backend\db.py","app\backend\auth.py",
        "app\backend\engine.py","app\backend\worker.py","app\backend\server.py",
        "app\desktop.py"
    ) | ForEach-Object { Join-Path $Root $_ }
    & $Py -m py_compile @pyFiles
    if ($LASTEXITCODE -ne 0) { Die "คอมไพล์ไม่ผ่าน — แก้โค้ดก่อนแล้วรันใหม่" }
    Ok "โค้ด Python คอมไพล์ผ่านทั้งหมด"
} else {
    Warn "1/6 ข้ามคอมไพล์ตรวจโค้ด (ไม่พบ runtime\python.exe) — แนะนำรัน build.ps1 เต็มเมื่อออกจริง"
}

# ---------- 2) ใบรับรอง self-signed (ใช้ซ้ำถ้ามี เพื่อให้เป็นลายเซ็นเดียวกับที่ปลายทางเชื่อถือแล้ว) ----------
Info "2/6 เตรียมใบรับรอง self-signed สำหรับเซ็นโค้ด"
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
    Warn ("สร้างใบรับรองใหม่ (อายุ {0} ปี, RSA2048/SHA256) Thumbprint={1} — เครื่องปลายทางต้องรัน เชื่อถือใบรับรอง.bat ใหม่" -f $CertYears, $cert.Thumbprint)
} else {
    Ok ("ใช้ใบรับรองเดิม Thumbprint={0}" -f $cert.Thumbprint)
}

# ---------- 3) staging ชุดอัปเดต (app\ สะอาด — กันข้อมูลส่วนตัว) ----------
Info "3/6 เตรียม staging ชุดอัปเดต (app\ ไม่รวม data/uploads)"
if (Test-Path (Join-Path $BuildDir "update")) { Remove-Item (Join-Path $BuildDir "update") -Recurse -Force }
New-Item -ItemType Directory -Force -Path (Join-Path $UpStage "app") | Out-Null
$excludeDirs = @(
    (Join-Path $AppSrc "backend\data"),
    (Join-Path $AppSrc "backend\uploads")
)
robocopy $AppSrc (Join-Path $UpStage "app") /E /XD @excludeDirs "__pycache__" /XF "*.pyc" /NFL /NDL /NJH /NJS /NP > $null
if ($LASTEXITCODE -ge 8) { Die "ก๊อป app\ เข้า staging ล้มเหลว (robocopy code $LASTEXITCODE)" }
# ไฟล์ประกอบชุดอัปเดต (ตัวอัปเดต + ตัวติดตั้งใบรับรอง) — ก๊อปจากรากรีโป
foreach ($f in 'Update.ps1','อัปเดต.bat','เชื่อถือใบรับรอง.bat') {
    $srcF = Join-Path $Root $f
    if (Test-Path $srcF) { Copy-Item $srcF (Join-Path $UpStage $f) -Force }
    else { Warn "ไม่พบ $f ในรากรีโป — ข้าม" }
}
Ok "staging: $UpStage"

# ---------- 4) เซ็น Update.ps1 (สำเนาใน staging) + ส่งออกใบรับรองสาธารณะ ----------
Info "4/6 เซ็นโค้ด Update.ps1 (self-sign) + ส่งออกใบรับรอง"
$stagedUpdate = Join-Path $UpStage "Update.ps1"
if (-not (Test-Path $stagedUpdate)) { Die "ไม่พบ Update.ps1 ใน staging" }
Set-AuthenticodeSignature -FilePath $stagedUpdate -Certificate $cert -HashAlgorithm SHA256 | Out-Null
$sig = Get-AuthenticodeSignature -FilePath $stagedUpdate
$signedByUs = $sig.SignerCertificate -and ($sig.SignerCertificate.Thumbprint -eq $cert.Thumbprint)
if (-not $signedByUs) { Die "เซ็น Update.ps1 ไม่สำเร็จ: $($sig.Status) - $($sig.StatusMessage)" }
if ($sig.Status -eq 'Valid') { Ok "เซ็น Update.ps1 สำเร็จ (Valid)" }
else { Ok "เซ็น Update.ps1 แล้ว (ลายเซ็นฝังในไฟล์; สถานะเครื่องนี้: $($sig.Status) ปกติของ self-signed)" }
Export-Certificate -Cert $cert -FilePath (Join-Path $UpStage "CRIMES-AUTO-cert.cer") -Type CERT | Out-Null
Ok "ส่งออกใบรับรองสาธารณะ: CRIMES-AUTO-cert.cer"

# ---------- 5) แพ็กเป็น zip ----------
Info "5/6 บีบชุดอัปเดตเป็น zip"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
if (Test-Path $UpdateZip) { Remove-Item $UpdateZip -Force }
Push-Location (Split-Path $UpStage)   # = build\update
& "$env:SystemRoot\System32\tar.exe" -a -c -f $UpdateZip "CRIMES_AUTO_update"
$upRc = $LASTEXITCODE
Pop-Location
if ($upRc -ne 0 -or -not (Test-Path $UpdateZip)) { Die "สร้างชุดอัปเดตไม่สำเร็จ (tar code $upRc)" }
$upMb = (Get-Item $UpdateZip).Length / 1MB
# SHA-256 ของไฟล์ zip — เอาไปใส่ช่อง sha256 ใน update-manifest.json เพื่อให้เครื่องลูกตรวจ integrity
$sha256 = (Get-FileHash -Algorithm SHA256 -Path $UpdateZip).Hash.ToLower()

# ---------- 6) สร้าง update-manifest.json อัตโนมัติ (พร้อมก๊อปไปวางใน repo C-auto-updates) ----------
Info "6/6 สร้าง update-manifest.json (เติม version/url/sha256 ให้อัตโนมัติ)"
$RepoOwner = "bng1689-dev"
$UpdatesRepo = "C-auto-updates"
$RawBase = "https://raw.githubusercontent.com/$RepoOwner/$UpdatesRepo/main"
$ZipUrl  = "$RawBase/CRIMES_AUTO_update_v$Version.zip"
$ManifestUrl = "$RawBase/update-manifest.json"
# คง notes เดิมจาก update-manifest.json ในรากรีโป (ถ้ามี) ไม่งั้นใส่ข้อความเริ่มต้น
$notes = ""
$repoManifest = Join-Path $Root "update-manifest.json"
if (Test-Path $repoManifest) {
    try { $notes = (Get-Content $repoManifest -Raw -Encoding UTF8 | ConvertFrom-Json).notes } catch { $notes = "" }
}
if ([string]::IsNullOrWhiteSpace($notes)) { $notes = "เวอร์ชัน $Version" }
# escape สำหรับใส่ในสตริง JSON (backslash ก่อน แล้วค่อย quote)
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
# ต้องเขียนแบบ UTF-8 "ไม่มี BOM" — ฝั่งแอปอ่านด้วย json.loads(decode utf-8) ถ้ามี BOM จะ parse พัง
[System.IO.File]::WriteAllText($outManifest, $manifestJson, (New-Object System.Text.UTF8Encoding($false)))
Ok "manifest: $outManifest"

Write-Host ""
Write-Host "========================================================" -ForegroundColor Green
Write-Host ("  สร้างชุดอัปเดตสำเร็จ!  เวอร์ชัน {0}" -f $Version) -ForegroundColor Green
Write-Host ("  ไฟล์ zip : {0}  ({1:N1} MB)" -f (Split-Path $UpdateZip -Leaf), $upMb) -ForegroundColor Green
Write-Host ("  manifest : {0}" -f (Split-Path $outManifest -Leaf)) -ForegroundColor Green
Write-Host ("  ที่เก็บ   : {0}" -f $DistDir) -ForegroundColor Green
Write-Host ("  ลายเซ็น  : self-signed ({0})" -f $CertSubject) -ForegroundColor Green
Write-Host ("  SHA-256  : {0}" -f $sha256) -ForegroundColor Green
Write-Host "========================================================" -ForegroundColor Green
Write-Host ("  ขั้นต่อไป — อัป 2 ไฟล์นี้ขึ้น repo สาธารณะ {0}/{1} (branch main, ที่ราก):" -f $RepoOwner, $UpdatesRepo) -ForegroundColor Yellow
Write-Host ("   1) dist\CRIMES_AUTO_update_v{0}.zip" -f $Version) -ForegroundColor Yellow
Write-Host "   2) dist\update-manifest.json  (สร้างให้แล้ว — sha256 เติมให้เรียบร้อย)" -ForegroundColor Yellow
Write-Host ("   -> เครื่องลูกตรวจอัปเดตจาก: {0}" -f $ManifestUrl) -ForegroundColor DarkGray
Write-Host ""
Write-Host "  เนื้อหา update-manifest.json ที่สร้าง (ถ้าต้องก๊อปเอง):" -ForegroundColor DarkGray
Write-Host $manifestJson -ForegroundColor Gray
