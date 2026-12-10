import http.server, socketserver, subprocess, json, time, os, threading

STATE_FILE = "/workspaces/linein/.xray/usage_state.json"

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                return json.load(f)
        except:
            pass
    return {"saved_up": 0, "saved_down": 0, "saved_runtime": 0}

def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)

state = load_state()
last_xray_up = 0
last_xray_down = 0
last_tick = time.time()

def fmt_bytes(b):
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if b < 1024: return f"{b:.2f} {unit}"
        b /= 1024
    return f"{b:.2f} PB"

def get_xray_raw():
    try:
        out = subprocess.check_output(["/workspaces/linein/.xray/xray", "api", "statsquery", "--server=127.0.0.1:10085"], stderr=subprocess.DEVNULL).decode()
        data = json.loads(out)
        up = down = 0
        for item in data.get("stat", []):
            name = item.get("name", "")
            val = int(item.get("value", 0))
            if "user>>>user@codespace>>>traffic>>>uplink" in name: up = val
            elif "user>>>user@codespace>>>traffic>>>downlink" in name: down = val
        return up, down
    except:
        return 0, 0

def tracker_loop():
    global state, last_xray_up, last_xray_down, last_tick
    while True:
        time.sleep(5)
        now = time.time()
        dt = int(now - last_tick)
        last_tick = now
        
        cur_up, cur_down = get_xray_raw()
        diff_up = cur_up - last_xray_up if cur_up >= last_xray_up else cur_up
        diff_down = cur_down - last_xray_down if cur_down >= last_xray_down else cur_down
        
        last_xray_up = cur_up
        last_xray_down = cur_down
        
        state["saved_up"] += diff_up
        state["saved_down"] += diff_down
        state["saved_runtime"] += dt
        save_state(state)

threading.Thread(target=tracker_loop, daemon=True).start()

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        global state, last_xray_up, last_xray_down
        if self.path == "/reset":
            state = {"saved_up": 0, "saved_down": 0, "saved_runtime": 0}
            save_state(state)
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
            return

        total_up = state["saved_up"]
        total_down = state["saved_down"]
        total_sec = state["saved_runtime"]
        
        hrs, rem = divmod(total_sec, 3600)
        mins, secs = divmod(rem, 60)
        
        with open("/workspaces/linein/.xray/config.json") as f:
            cfg = json.load(f)
            uuid = cfg["inbounds"][0]["settings"]["clients"][0]["id"]
        
        cs_name = os.environ.get("CODESPACE_NAME", "turbo-eureka-pj44pwpvp7xgc6xq7")
        host = f"{cs_name}-8080.app.github.dev"
        vless_link = f"vless://{uuid}@{host}:443?security=tls&sni={host}&host={host}&fp=chrome&type=ws&path=%2Fws%3Fed%3D2048#Codespace-WS"

        html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="5">
<title>Xray Persistent Monitor</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0f172a;color:#f8fafc;display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0;padding:16px}}
.card{{background:#1e293b;padding:24px;border-radius:16px;max-width:440px;width:100%;box-shadow:0 10px 25px rgba(0,0,0,0.4)}}
h2{{margin:0 0 16px;color:#38bdf8;font-size:20px;display:flex;justify-content:space-between;align-items:center}}
.badge{{background:#10b981;color:#064e3b;font-size:12px;padding:4px 10px;border-radius:99px;font-weight:700}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:16px}}
.box{{background:#0f172a;padding:14px;border-radius:12px;text-align:center}}
.label{{font-size:12px;color:#94a3b8;margin-bottom:4px}}
.val{{font-size:18px;font-weight:700;color:#f1f5f9}}
.total{{grid-column:span 2;border:1px solid #334155}}
textarea{{width:100%;height:70px;background:#0f172a;color:#cbd5e1;border:1px solid #334155;border-radius:8px;padding:8px;font-size:11px;box-sizing:border-box;resize:none}}
.btn-row{{display:flex;gap:10px;margin-top:10px}}
button{{flex:1;padding:10px;background:#38bdf8;color:#0f172a;border:none;border-radius:8px;font-weight:700;cursor:pointer}}
.reset{{background:#ef4444;color:#fff;flex:0.4}}
</style></head><body>
<div class="card">
  <h2>Xray Monitor <span class="badge">SAVED</span></h2>
  <div class="grid">
    <div class="box"><div class="label">Download</div><div class="val">{fmt_bytes(total_down)}</div></div>
    <div class="box"><div class="label">Upload</div><div class="val">{fmt_bytes(total_up)}</div></div>
    <div class="box total"><div class="label">Total Data Used (Persistent)</div><div class="val" style="color:#38bdf8">{fmt_bytes(total_up+total_down)}</div></div>
    <div class="box total"><div class="label">Total Runtime (Max 60h/mo)</div><div class="val" style="color:#a78bfa">{hrs}h {mins}m {secs}s</div></div>
  </div>
  <div class="label">VLESS Config Link:</div>
  <textarea id="link" readonly>{vless_link}</textarea>
  <div class="btn-row">
    <button onclick="navigator.clipboard.writeText(document.getElementById('link').value);this.innerText='Copied!'">Copy VLESS Link</button>
    <button class="reset" onclick="if(confirm('Reset all stats to 0?')) location.href='/reset'">Reset</button>
  </div>
</div></body></html>"""
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())
    def log_message(self, format, *args): pass

socketserver.TCPServer.allow_reuse_address = True
with socketserver.TCPServer(("0.0.0.0", 8081), Handler) as httpd:
    httpd.serve_forever()
