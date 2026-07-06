"""รวม style.css + templates/app.html + static/app.js เป็นไฟล์เดียว frontend/index.html

ใช้เมื่อแก้ไฟล์ต้นทาง (static/style.css, static/app.js, templates/app.html) แล้วต้องการ
สร้างไฟล์ HTML เดียวใหม่:  python frontend/build.py
"""
from pathlib import Path

FE = Path(__file__).resolve().parent
css = (FE / "static" / "style.css").read_text(encoding="utf-8")
appjs = (FE / "static" / "app.js").read_text(encoding="utf-8")
apphtml = (FE / "templates" / "app.html").read_text(encoding="utf-8")

# ── ดึงเฉพาะเนื้อ <body> (ตัด <head> และ <script src> ท้ายไฟล์ทิ้ง) ──
body = apphtml.split("<body>", 1)[1].split("<script", 1)[0]

# ปุ่มออกจากระบบ: เปลี่ยนจากลิงก์ Jinja เป็นปุ่ม client-side
body = body.replace(
    "<a class=\"logout\" href=\"{{ url_for('logout') }}\">ออกจากระบบ</a>",
    '<a class="logout" id="btnLogout" href="#">ออกจากระบบ</a>',
)

# ── ปรับ app.js: 401 ไม่ redirect แต่โชว์หน้า login, และ init ให้ auth คุม ──
appjs = appjs.replace('location.href = "/login";', "showAuth('login');")

init_old = (
    "/* ---------- init ---------- */\n"
    "loadMe().then(()=>{\n"
    "  loadDashboard();\n"
    "  poll();\n"
    "});"
)
init_new = (
    "/* ---------- init (auth-controlled) ---------- */\n"
    "let __booted=false;\n"
    "function bootApp(){ if(__booted) return; __booted=true; loadMe().then(()=>{ loadDashboard(); poll(); }); }"
)
assert init_old in appjs, "ไม่พบบล็อก init เดิมใน app.js — โครงสร้างเปลี่ยนไป?"
appjs = appjs.replace(init_old, init_new)

# ── หน้าจอ auth (login + setup) ──
AUTH = """<div id="screen-auth" class="hidden" style="display:grid;place-items:center;min-height:100vh;background:radial-gradient(900px 500px at 50% -10%,rgba(59,130,246,.18),transparent),var(--bg)">
  <div class="login-card">
    <div class="brand">
      <div class="brand-mark">
        <svg viewBox="0 0 32 32" xmlns="http://www.w3.org/2000/svg" aria-label="CRIMES AUTO">
          <defs><linearGradient id="lgAuth" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3b82f6"/><stop offset="1" stop-color="#22d3ee"/></linearGradient></defs>
          <path d="M16 1.5l12.5 4.6v8.4c0 7.7-5.2 13.7-12.5 16.5C8.7 28.2 3.5 22.2 3.5 14.5V6.1z" fill="url(#lgAuth)"/>
          <circle cx="13.7" cy="13.7" r="5" fill="none" stroke="#08141f" stroke-width="2.3"/>
          <line x1="17.6" y1="17.6" x2="22.6" y2="22.6" stroke="#08141f" stroke-width="2.8" stroke-linecap="round"/>
        </svg>
      </div>
      <div>
        <div class="brand-title">CRIMES AUTO</div>
        <div class="brand-sub">ระบบค้นประวัติอัตโนมัติ</div>
      </div>
    </div>
    <div id="authLoginBox">
      <h2>เข้าสู่ระบบ</h2>
      <form id="authLoginForm" autocomplete="on">
        <input id="authLoginUser" class="field" placeholder="ชื่อผู้ใช้" autocomplete="username" required>
        <input id="authLoginPw" class="field" type="password" placeholder="รหัสผ่าน" autocomplete="current-password" required>
        <div id="authLoginErr" class="err" style="display:none"></div>
        <button class="btn-primary" type="submit">เข้าสู่ระบบ</button>
      </form>
    </div>
    <div id="authSetupBox" class="hidden">
      <h2>สร้างบัญชี Super Admin</h2>
      <p class="muted">สร้างบัญชีผู้ดูแลระบบคนแรก</p>
      <form id="authSetupForm" autocomplete="on">
        <input id="suUser" class="field" placeholder="ชื่อผู้ใช้ (≥ 3 ตัว)" required>
        <input id="suName" class="field" placeholder="ชื่อที่แสดง (เช่น User Name)">
        <input id="suPw" class="field" type="password" placeholder="รหัสผ่าน (≥ 6 ตัว)" required>
        <input id="suPw2" class="field" type="password" placeholder="ยืนยันรหัสผ่าน" required>
        <div id="authSetupErr" class="err" style="display:none"></div>
        <button class="btn-primary" type="submit">สร้างบัญชี Super Admin</button>
      </form>
    </div>
    <div class="login-foot">🔒 ข้อมูลทั้งหมดเก็บในเครื่องนี้เท่านั้น</div>
  </div>
</div>
"""

# ── glue: สลับหน้า auth/app + จัดการ login/setup/logout ──
GLUE = """
/* ===== auth screen control (single-page) ===== */
function showAuth(mode){
  document.getElementById('screen-app').classList.add('hidden');
  document.getElementById('screen-auth').classList.remove('hidden');
  var login = mode!=='setup';
  document.getElementById('authLoginBox').classList.toggle('hidden', !login);
  document.getElementById('authSetupBox').classList.toggle('hidden', login);
}
function showApp(){
  document.getElementById('screen-auth').classList.add('hidden');
  document.getElementById('screen-app').classList.remove('hidden');
  bootApp();
}
function _setErr(id,msg){ var e=document.getElementById(id); if(!e) return; e.textContent=msg||''; e.style.display=msg?'block':'none'; }
async function checkAuth(){
  try{ var r=await fetch('/api/me'); if(r.ok){ showApp(); return; } }catch(e){}
  var st={configured:true};
  try{ st=await (await fetch('/api/auth/state')).json(); }catch(e){}
  showAuth(st.configured ? 'login' : 'setup');
}
document.getElementById('authLoginForm').addEventListener('submit', async function(e){
  e.preventDefault(); _setErr('authLoginErr','');
  var body={username:document.getElementById('authLoginUser').value.trim(), password:document.getElementById('authLoginPw').value};
  var r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  var d={}; try{ d=await r.json(); }catch(e){}
  if(r.ok && d.ok){ document.getElementById('authLoginPw').value=''; showApp(); }
  else { _setErr('authLoginErr', d.error||'เข้าสู่ระบบไม่สำเร็จ'); }
});
document.getElementById('authSetupForm').addEventListener('submit', async function(e){
  e.preventDefault(); _setErr('authSetupErr','');
  var body={username:document.getElementById('suUser').value.trim(), display_name:document.getElementById('suName').value.trim(), password:document.getElementById('suPw').value, password2:document.getElementById('suPw2').value};
  var r=await fetch('/api/setup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  var d={}; try{ d=await r.json(); }catch(e){}
  if(r.ok && d.ok){ showApp(); }
  else { _setErr('authSetupErr', d.error||'สร้างบัญชีไม่สำเร็จ'); }
});
(function(){ var lo=document.getElementById('btnLogout');
  if(lo) lo.addEventListener('click', async function(e){ e.preventDefault(); try{ await fetch('/api/logout',{method:'POST'}); }catch(e){} location.reload(); });
})();
checkAuth();
"""

# ── ประกอบเป็นไฟล์เดียว ──
html = (
    '<!DOCTYPE html>\n<html lang="th">\n<head>\n'
    '<meta charset="utf-8">\n'
    '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
    "<title>CRIMES AUTO</title>\n"
    "<style>\n" + css + "\n</style>\n</head>\n<body>\n"
    + AUTH
    + '<div id="screen-app" class="hidden">\n' + body + "\n</div>\n"
    + "<script>\n" + appjs + "\n" + GLUE + "\n</script>\n</body>\n</html>\n"
)

out = FE / "index.html"
out.write_text(html, encoding="utf-8")
print(f"สร้างไฟล์เดียวสำเร็จ: {out}  ({len(html):,} ตัวอักษร)")
