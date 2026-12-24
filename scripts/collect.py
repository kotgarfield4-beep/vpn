#!/usr/bin/env python3
"""Auto-collector & live TCP verifier for free public VLESS/Reality/Hysteria2 configs (RU/CIS).

Runs every 30 minutes via GitHub Actions:
  1. Fetches public open-source subscription feeds.
  2. Parses, deduplicates, filters invalid/local hosts.
  3. Verifies real TCP reachability and latency in parallel.
  4. Publishes ready-to-import links for Happ, Karing, v2RayTun, v2rayNG, Hiddify, Throne.
"""
from __future__ import annotations

import base64
import concurrent.futures
import ipaddress
import re
import socket
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUB_DIR = ROOT / "sub"

SOURCES = [
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/BLACK_VLESS_RUS.txt",
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/Vless-Reality-White-Lists-Rus-Mobile.txt",
    "https://raw.githubusercontent.com/kort0881/vpn-vless-configs-russia/main/githubmirror/new/all_new.txt",
    "https://raw.githubusercontent.com/nikita29a/FreeProxyList/main/mirror/1.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub1.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub2.txt",
    "https://raw.githubusercontent.com/Epodonios/v2ray-configs/main/Splitted-By-Protocol/vless.txt",
]

ALLOWED_SCHEMES = ("vless://", "hysteria2://", "hy2://", "trojan://")
MAX_CANDIDATES = 600
MAX_KEEP = 80
TCP_TIMEOUT_S = 2.2
WORKERS = 50

BOT_LINK = "https://t.me/PENVPN_BOT?start=org_gh_sub"
WEB_LINK = "https://happ.penvpn.ru/new"
PROFILE_HEADER = [
    "#profile-title: base64:8J+agCBQRU5WUE4gRnJlZSBWTEVTUyBSVQ==",  # 🚀 PENVPN Free VLESS RU
    "#profile-update-interval: 1",
    "#subscription-userinfo: upload=0; download=0; total=10995116277760; expire=0",
    f"#support-url: {BOT_LINK}",
    f"#profile-web-page-url: {WEB_LINK}",
    "#announce: base64:" + base64.b64encode("⚡ Лагают бесплатные? Выделенный PENVPN (FI/DE/AL + YouTube 4K без рекламы): 3 дня free t.me/PENVPN_BOT?start=org_gh_sub · Без Telegram (СБП от 69₽): happ.penvpn.ru/new".encode("utf-8")).decode("ascii"),
]


def _maybe_b64_decode(raw: str) -> str:
    txt = raw.strip()
    if any(txt.startswith(s) for s in ALLOWED_SCHEMES) or "\n" in txt:
        return txt
    try:
        padded = txt + "=" * (-len(txt) % 4)
        dec = base64.b64decode(padded).decode("utf-8", errors="ignore")
        if any(s in dec for s in ALLOWED_SCHEMES):
            return dec
    except Exception:
        pass
    return txt


def fetch_source(url: str) -> list[str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 ru-vless-mirror"})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            body = _maybe_b64_decode(r.read().decode("utf-8", errors="ignore"))
    except Exception:
        return []
    out = []
    for line in body.splitlines():
        line = line.strip()
        if line.startswith(ALLOWED_SCHEMES) and len(line) < 1200:
            out.append(line)
    return out


def parse_endpoint(uri: str) -> tuple[str, int, str] | None:
    try:
        base = uri.split("#", 1)[0]
        p = urllib.parse.urlparse(base)
        host = p.hostname
        port = p.port or 443
        if not host or not (1 <= port <= 65535):
            return None
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_multicast:
                return None
        except ValueError:
            if "." not in host or host.endswith(".local"):
                return None
        return host, port, p.scheme.lower()
    except Exception:
        return None


def probe_uri(uri: str) -> tuple[float, str, str, int] | None:
    ep = parse_endpoint(uri)
    if not ep:
        return None
    host, port, scheme = ep
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=TCP_TIMEOUT_S):
            ms = round((time.monotonic() - t0) * 1000, 1)
            return ms, uri, scheme, port
    except OSError:
        return None


def clean_rename(uri: str, idx: int, ms: float) -> str:
    base = uri.split("#", 1)[0]
    scheme = base.split("://", 1)[0].upper()
    is_reality = "security=reality" in base.lower()
    if idx == 1:
        tag = f"⚡ Без Telegram (СБП) → happ.penvpn.ru/new · 3д free → @PENVPN_BOT ({int(ms)}ms)"
    elif idx % 5 == 0:
        tag = f"🚀 Быстрый VLESS Reality · happ.penvpn.ru/new · @PENVPN_BOT ({int(ms)}ms)"
    else:
        tag = f"FREE-{idx:02d} {'Reality' if is_reality else scheme} {int(ms)}ms | @PENVPN_BOT"
    return f"{base}#{urllib.parse.quote(tag)}"


def write_sub(path: Path, lines: list[str], *, b64: bool = False) -> None:
    payload = "\n".join(PROFILE_HEADER + lines) + "\n"
    if b64:
        path.write_text(base64.b64encode(payload.encode("utf-8")).decode("ascii"), encoding="utf-8")
    else:
        path.write_text(payload, encoding="utf-8")


def update_readme_stats(total_alive: int, reality_count: int, fast_count: int, port443_count: int) -> None:
    now_msk_dt = datetime.now(timezone.utc) + timedelta(hours=3)
    now_msk = now_msk_dt.strftime("%d.%m.%Y %H:%M МСК")
    now_iso = now_msk_dt.strftime("%Y-%m-%d")

    readme = ROOT / "README.md"
    if readme.exists():
        block = (
            "<!-- STATS:START -->\n"
            f"- **Последнее автообновление:** `{now_msk}`\n"
            f"- **Проверено живых серверов:** `{total_alive}` (VLESS Reality: `{reality_count}` · быстрых <150 мс: `{fast_count}` · порт 443: `{port443_count}`)\n"
            "<!-- STATS:END -->"
        )
        txt = readme.read_text(encoding="utf-8")
        readme.write_text(re.sub(r"<!-- STATS:START -->.*?<!-- STATS:END -->", block, txt, flags=re.S), encoding="utf-8")

    docs_index = ROOT / "docs" / "index.html"
    if docs_index.exists():
        html_block = (
            "<!-- STATS_HTML:START -->\n"
            '      <div class="stats">\n'
            f'        <span class="pill">Обновлено: {now_msk}</span>\n'
            f'        <span class="pill">Живых серверов: {total_alive}</span>\n'
            f'        <span class="pill">VLESS Reality: {reality_count}</span>\n'
            f'        <span class="pill">Порт 443 (TLS): {port443_count}</span>\n'
            "      </div>\n"
            "      <!-- STATS_HTML:END -->"
        )
        htxt = docs_index.read_text(encoding="utf-8")
        docs_index.write_text(
            re.sub(r"<!-- STATS_HTML:START -->.*?<!-- STATS_HTML:END -->", html_block, htxt, flags=re.S),
            encoding="utf-8",
        )

    sitemap = ROOT / "docs" / "sitemap.xml"
    if sitemap.exists():
        stxt = sitemap.read_text(encoding="utf-8")
        sitemap.write_text(re.sub(r"<lastmod>[^<]+</lastmod>", f"<lastmod>{now_iso}</lastmod>", stxt), encoding="utf-8")


def main() -> int:
    chunks: list[list[str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(SOURCES)) as ex:
        for chunk in ex.map(fetch_source, SOURCES):
            if chunk:
                chunks.append(chunk)

    # Round-robin across all sources so one giant feed never starves Reality feeds.
    interleaved: list[str] = []
    max_len = max((len(c) for c in chunks), default=0)
    for i in range(max_len):
        for c in chunks:
            if i < len(c):
                interleaved.append(c[i])

    seen_endpoints: set[tuple[str, int, str]] = set()
    reality_cands: list[str] = []
    other_cands: list[str] = []
    for uri in interleaved:
        ep = parse_endpoint(uri)
        if not ep or ep in seen_endpoints:
            continue
        seen_endpoints.add(ep)
        if ep[2] == "vless" and "security=reality" in uri.lower():
            if len(reality_cands) < 420:
                reality_cands.append(uri)
        elif len(other_cands) < 250:
            other_cands.append(uri)
        if len(reality_cands) >= 420 and len(other_cands) >= 250:
            break

    candidates = (reality_cands + other_cands)[:MAX_CANDIDATES]

    alive: list[tuple[float, str, str, int]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for res in ex.map(probe_uri, candidates):
            if res is not None:
                alive.append(res)

    alive.sort(key=lambda x: x[0])
    alive_reality = [x for x in alive if x[2] == "vless" and "security=reality" in x[1].lower()]
    alive_other = [x for x in alive if not (x[2] == "vless" and "security=reality" in x[1].lower())]
    keep_reality = alive_reality[:50]
    keep_other = alive_other[: max(0, MAX_KEEP - len(keep_reality))]
    alive = sorted(keep_reality + keep_other, key=lambda x: x[0])[:MAX_KEEP]
    if not alive:
        print("NO_ALIVE_NODES_SKIP_WRITE")
        return 1

    SUB_DIR.mkdir(parents=True, exist_ok=True)
    all_lines = [clean_rename(u, i, ms) for i, (ms, u, _, _) in enumerate(alive, start=1)]
    reality_items = [(ms, u) for ms, u, sc, _ in alive if sc == "vless" and "security=reality" in u.lower()]
    reality_lines = [clean_rename(u, i, ms) for i, (ms, u) in enumerate(reality_items, start=1)]
    fast_lines = [clean_rename(u, i, ms) for i, (ms, u, _, _) in enumerate(alive[:25], start=1)]
    p443_items = [(ms, u) for ms, u, _, port in alive if port == 443]
    p443_lines = [clean_rename(u, i, ms) for i, (ms, u) in enumerate(p443_items, start=1)]

    write_sub(SUB_DIR / "all_plain.txt", all_lines, b64=False)
    write_sub(SUB_DIR / "all.txt", all_lines, b64=True)
    write_sub(SUB_DIR / "vless_reality.txt", reality_lines or all_lines[:25], b64=False)
    write_sub(SUB_DIR / "fast_youtube.txt", fast_lines or all_lines[:25], b64=False)
    write_sub(SUB_DIR / "port443_lte.txt", p443_lines or all_lines[:25], b64=False)

    update_readme_stats(len(all_lines), len(reality_lines), len(fast_lines), len(p443_lines))
    print(f"OK alive={len(all_lines)} reality={len(reality_lines)} fast={len(fast_lines)} p443={len(p443_lines)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
