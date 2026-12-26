#!/usr/bin/env python3
"""SweaterDuty — Ben's personal duty agent on a Fly.io Sprite.

Lives on a Sprite, reads GitHub through a Sprites connector (the credential
never enters the Sprite: no Authorization header is ever sent by this code),
scores what itches most, picks one next stitch, and knits the brief into a
gloriously ugly sweater. Remembers wakes and seen repos in state.json beside
this file, so it picks up where it left off between sleeps.

Stdlib only. Serves on $PORT (default 8080):
  GET /           ugly-sweater brief page
  GET /api/brief  same brief as JSON (live connector evidence)
  GET /healthz    ok
"""
import html
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = HERE / "state.json"
CACHE_SECONDS = 600
_cache = {"at": 0.0, "brief": None}


def load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {"wakes": 0, "seen_repos": [], "last_stitch": None}


def save_state(state):
    try:
        STATE.write_text(json.dumps(state, indent=2))
    except Exception:
        pass


def discover_gateway():
    """Find the GitHub connector gateway base URL from inside the Sprite."""
    env_url = os.environ.get("CONNECTOR_GATEWAY_URL", "").strip()
    if env_url:
        return env_url.rstrip("/"), "env"
    # Sprites 2: sprite-env knows the gateway for this Sprite.
    try:
        out = subprocess.run(
            ["sprite-env", "connectors", "find", "github", "--json"],
            capture_output=True, text=True, timeout=20,
        )
        data = json.loads(out.stdout or "{}")
        conn = data.get("connector") or {}
        url = conn.get("gateway_base_url")
        if data.get("match") == "connected" and url:
            return url.rstrip("/"), "sprite-env"
        if data.get("match"):
            return None, f"sprite-env match={data.get('match')}"
    except Exception as exc:  # sprite-env absent locally, etc.
        last = f"sprite-env unavailable ({type(exc).__name__})"
    else:
        last = "sprite-env gave no gateway"
    # Fallback: gateway list endpoints (Sprites 2, then Sprites 1).
    for base in ("http://sprite.internal/v1/gateway",
                 "https://api.sprites.dev/v1/gateway"):
        try:
            req = urllib.request.Request(
                f"{base}/list?provider=github",
                headers={"Accept": "application/json",
                         "User-Agent": "SweaterDuty/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            for bucket in ("connections", "connectors", "results"):
                for item in data.get(bucket, []) if isinstance(data, dict) else []:
                    url = item.get("gateway_base_url") if isinstance(item, dict) else None
                    if url:
                        return url.rstrip("/"), f"gateway list {base}"
        except Exception:
            continue
    return None, last


def gateway_get(base, path):
    """GET through the connector gateway. No Authorization header: the
    gateway identifies this Sprite and attaches the stored credential."""
    req = urllib.request.Request(
        base + path,
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "SweaterDuty/1.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8", "replace"))


def itch_score(repo, now):
    score = 0
    reasons = []
    open_issues = repo.get("open_issues_count") or 0
    if open_issues:
        score += min(open_issues * 3, 30)
        reasons.append(f"{open_issues} open issue/PR")
    pushed = repo.get("pushed_at") or ""
    try:
        pushed_ts = time.mktime(time.strptime(pushed, "%Y-%m-%dT%H:%M:%SZ"))
        age_days = max((now - pushed_ts) / 86400, 0)
    except Exception:
        age_days = 999
    if age_days < 2:
        score += 25
        reasons.append("baru disentuh <2 hari")
    elif age_days < 14:
        score += 12
        reasons.append("aktif 2 minggu ini")
    elif age_days > 90:
        score += 8
        reasons.append("tidur >90 hari, mungkin butuh dibangunkan")
    if repo.get("fork"):
        score -= 5
    if repo.get("archived"):
        score -= 50
        reasons.append("archived")
    return score, reasons


def build_brief():
    now = time.time()
    if _cache["brief"] and now - _cache["at"] < CACHE_SECONDS:
        return _cache["brief"]
    state = load_state()
    state["wakes"] = int(state.get("wakes", 0)) + 1
    brief = {
        "agent": "SweaterDuty",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "wakes": state["wakes"],
        "connector": "github (Sprites connector, credential off-Sprite)",
        "live": False,
        "endpoints_ok": [],
        "repos": [],
        "next_stitch": None,
        "note": None,
    }
    base, how = discover_gateway()
    brief["discovery"] = how
    if not base:
        brief["note"] = ("Connector GitHub belum bisa dipakai dari Sprite ini "
                         f"({how}). Cek policy connector di dashboard Fly.")
        save_state(state)
        _cache.update(at=now, brief=brief)
        return brief
    try:
        status, user = gateway_get(base, "/user")
        brief["endpoints_ok"].append(f"GET /user -> {status}")
        brief["github_login"] = user.get("login")
        status, repos = gateway_get(
            base, "/user/repos?per_page=50&sort=pushed&affiliation=owner")
        brief["endpoints_ok"].append(f"GET /user/repos -> {status}")
    except urllib.error.HTTPError as exc:
        brief["note"] = f"Gateway menjawab HTTP {exc.code} — cek policy/scope connector."
        save_state(state)
        _cache.update(at=now, brief=brief)
        return brief
    except Exception as exc:
        brief["note"] = f"Gateway tidak terjangkau ({type(exc).__name__})."
        save_state(state)
        _cache.update(at=now, brief=brief)
        return brief

    seen = set(state.get("seen_repos", []))
    scored = []
    for repo in repos if isinstance(repos, list) else []:
        score, reasons = itch_score(repo, now)
        is_new = repo.get("full_name") not in seen
        if is_new:
            score += 6
            reasons.append("baru pertama kali kulihat")
        scored.append({
            "name": repo.get("full_name"),
            "url": repo.get("html_url"),
            "description": repo.get("description"),
            "language": repo.get("language"),
            "open_issues": repo.get("open_issues_count"),
            "pushed_at": repo.get("pushed_at"),
            "itch": score,
            "why": reasons,
            "new_to_me": is_new,
        })
        seen.add(repo.get("full_name"))
    scored.sort(key=lambda r: r["itch"], reverse=True)
    brief["repos"] = scored[:8]
    brief["repo_count"] = len(scored)
    brief["live"] = True
    if scored:
        top = scored[0]
        brief["next_stitch"] = (
            f"Buka {top['name']} dulu — itch {top['itch']} "
            f"({'; '.join(top['why']) or 'paling atas hari ini'}). "
            "Satu jahitan saja, jangan semua sekaligus.")
        state["last_stitch"] = brief["next_stitch"]
    state["seen_repos"] = sorted(x for x in seen if x)
    save_state(state)
    _cache.update(at=now, brief=brief)
    return brief


def sweater_rows(brief):
    glyphs = ["🧶", "🦌", "🎄", "⭐", "🔔", "❄️", "🧦", "🎁"]
    rows = []
    names = [r["name"] or "?" for r in brief["repos"]] or ["sweater-duty"]
    for i in range(6):
        cells = []
        for j in range(10):
            seed = sum(ord(c) for c in names[(i + j) % len(names)]) + i * 7 + j
            cells.append(glyphs[seed % len(glyphs)])
        rows.append(" ".join(cells))
    return rows


def render_html(brief):
    esc = html.escape
    badge = ("LIVE — connector GitHub menjawab dari dalam Sprite"
             if brief["live"] else "BELUM LIVE — lihat catatan di bawah")
    repo_items = "".join(
        f'<li><a href="{esc(r["url"] or "#")}">{esc(r["name"] or "?")}</a> '
        f'— itch <b>{r["itch"]}</b> · {esc("; ".join(r["why"]))}'
        f'{" · <i>baru kulihat</i>" if r["new_to_me"] else ""}</li>'
        for r in brief["repos"]) or "<li>Belum ada repo terbaca.</li>"
    rows = "<br>".join(esc(r) for r in sweater_rows(brief))
    note = f'<p class="note">{esc(brief["note"])}</p>' if brief.get("note") else ""
    stitch = esc(brief.get("next_stitch") or "Belum ada jahitan — connector dulu.")
    endpoints = esc(", ".join(brief["endpoints_ok"]) or "—")
    login = esc(brief.get("github_login") or "?")
    return f"""<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SweaterDuty — Fly.io Hack-mas</title>
<style>
 body{{font-family:system-ui,sans-serif;margin:0;background:#7a1020;color:#fff8ec}}
 main{{max-width:760px;margin:0 auto;padding:24px 18px 48px}}
 .sweater{{background:repeating-linear-gradient(0deg,#0d6e3f 0 34px,#b8860b 34px 44px,#7a1020 44px 78px);
   border:6px dashed #fff8ec;border-radius:18px;padding:18px;text-align:center;
   font-size:26px;line-height:1.7;letter-spacing:2px}}
 .badge{{display:inline-block;background:#fff8ec;color:#7a1020;font-weight:700;
   padding:6px 12px;border-radius:999px;margin:14px 0}}
 .card{{background:#fff8ec;color:#33241a;border-radius:14px;padding:16px 20px;margin-top:16px}}
 a{{color:#0d6e3f}} .note{{color:#7a1020;font-weight:600}}
 small{{opacity:.85}}
</style></head><body><main>
<h1>🧶 SweaterDuty</h1>
<p>Agent pribadi Ben yang tinggal di Fly.io Sprite. Ia membaca GitHub lewat
Sprites connector — credential-nya tidak pernah masuk Sprite — menilai mana
yang paling gatal, memilih satu jahitan berikutnya, lalu merajut brief-nya
jadi sweater jelek ini. Ia ingat repo yang sudah dilihat antar-bangun.</p>
<div class="sweater">{rows}</div>
<div class="badge">{esc(badge)}</div>
<div class="card"><h2>Jahitan berikutnya</h2><p>{stitch}</p>{note}
<h2>Yang paling gatal</h2><ol>{repo_items}</ol>
<p><small>GitHub: {login} · endpoint connector ok: {endpoints} ·
bangun ke-{brief["wakes"]} · {esc(brief["generated_at"])} ·
JSON: <a href="/api/brief">/api/brief</a></small></p></div>
</main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/healthz":
            body, ctype = b"ok\n", "text/plain"
        elif self.path.startswith("/api/brief"):
            body = json.dumps(build_brief(), indent=2).encode()
            ctype = "application/json"
        elif self.path == "/" or self.path.startswith("/?"):
            body = render_html(build_brief()).encode()
            ctype = "text/html; charset=utf-8"
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found\n")
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"SweaterDuty listening on {port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
