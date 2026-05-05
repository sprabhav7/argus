from __future__ import annotations

import http.server
import threading
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock
from argus.models import CrawlConfig

import pytest


class _ArgusFixtureHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/static":
            body = (
                b"<!doctype html><html><body>"
                b"<a href='/about'>About</a>"
                b"<a href='https://other.example.com/x'>External</a>"
                b"<a href='mailto:nobody@example.com'>Mail</a>"
                b"<a href='/about'>Dup</a>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/spa":
            body = (
                b"<!doctype html>\n"
                b"<html>\n"
                b"<head><title>SPA fixture</title></head>\n"
                b"<body>\n"
                b'<div id="app"></div>\n'
                b"<script>\n"
                b"  document.addEventListener('DOMContentLoaded', function () {\n"
                b"    setTimeout(function () {\n"
                b"      var a = document.createElement('a');\n"
                b"      a.href = '/spa-injected';\n"
                b"      a.textContent = 'spa link';\n"
                b"      document.getElementById('app').appendChild(a);\n"
                b"    }, 50);\n"
                b"  });\n"
                b"</script>\n"
                b"</body>\n"
                b"</html>\n"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/redirect/in":
            self.send_response(302)
            self.send_header("Location", "/static")
            self.end_headers()
        elif self.path == "/redirect/out":
            self.send_response(302)
            self.send_header("Location", "https://example.com/landing")
            self.end_headers()
        elif self.path == "/redirect/mixed-case":
            self.send_response(302)
            self.send_header("Location", "https://EXAMPLE.com/landing")
            self.end_headers()
        elif self.path == "/404":
            body = b"<html><body><a href='/recovered'>recovered</a></body></html>"
            self.send_response(404)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/index":
            body = (
                b"<!doctype html><html><body>"
                b"<a href='/site-a/about'>About</a>"
                b"<a href='/site-a/contact'>Contact</a>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/about":
            body = b"<!doctype html><html><body><a href='/site-a/deep'>Deep</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/contact":
            body = b"<!doctype html><html><body>Contact leaf</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/deep":
            body = b"<!doctype html><html><body>Deep leaf</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/page1":
            body = b"<!doctype html><html><body><a href='/site-a/page3'>Three</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/page2":
            body = b"<!doctype html><html><body><a href='/site-a/page3'>Three</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/page3":
            body = b"<!doctype html><html><body>Three leaf</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/diamond-parent":
            body = (
                b"<!doctype html><html><body>"
                b"<a href='/site-a/page1'>One</a>"
                b"<a href='/site-a/page2'>Two</a>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/site-a/external-link":
            body = b"<!doctype html><html><body><a href='https://other.example.com/x'>Out</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/auth-required":
            cookie = self.headers.get("Cookie", "")
            if "argus_session=ok" in cookie:
                body = (
                    b"<!doctype html><html><body>"
                    b"<h1>Authenticated area</h1>"
                    b"<a href='/dashboard'>Dashboard</a>"
                    b"</body></html>"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(302)
                self.send_header("Location", "/login")
                self.end_headers()
        elif self.path == "/login":
            body = (
                b"<!doctype html><html><body>"
                b"<h1>Sign in</h1>"
                b"<form><input type='password' name='pw'></form>"
                b"<a href='/login/grant'>Grant session</a>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/login/grant":
            body = (
                b"<!doctype html><html><body>"
                b"<h1>Granted</h1>"
                b"<a href='/dashboard'>Dashboard</a>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Set-Cookie", "argus_session=ok; Path=/")
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/dashboard":
            cookie = self.headers.get("Cookie", "")
            if "argus_session=ok" in cookie:
                body = (
                    b"<!doctype html><html><body>"
                    b"<h1>Dashboard</h1>"
                    b"<a href='/dashboard/profile'>profile</a>"
                    b"</body></html>"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(302)
                self.send_header("Location", "/login")
                self.end_headers()
        elif self.path == "/dashboard/profile":
            cookie = self.headers.get("Cookie", "")
            if "argus_session=ok" in cookie:
                body = b"<!doctype html><html><body><h1>Profile</h1></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(302)
                self.send_header("Location", "/login")
                self.end_headers()
        elif self.path == "/redirect-to-localhost":
            port = self.server.server_address[1]
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/static")
            self.end_headers()
        elif self.path == "/assets-host":
            body = (
                b"<!doctype html><html><head>"
                b"<link rel='stylesheet' href='/style.css'>"
                b"</head><body>"
                b"<script src='/static.js'></script>"
                b"<img src='/img.png'>"
                b"<iframe src='/iframe.html'></iframe>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/iframe.html":
            body = b"<!doctype html><html><body><script src='/tracker.js'></script></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path in ("/style.css", "/static.js", "/img.png", "/tracker.js"):
            body = b"/* asset placeholder */"
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/has-external-link"):
            qs = self.path.split("?", 1)[1] if "?" in self.path else ""
            from urllib.parse import parse_qs

            target = parse_qs(qs).get("to", [""])[0]
            body = (
                b"<!doctype html><html><body>"
                b"<a href='" + target.encode("ascii") + b"'>External</a>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture
def argus_base_url() -> str:
    return "https://example.com/page"


@pytest.fixture
def crawl_config():
    return CrawlConfig(seed_url="https://example.com", depth=None)


@pytest.fixture
def mock_async_playwright():
    fake_context = AsyncMock()
    fake_context.on = MagicMock()
    fake_browser = AsyncMock()
    fake_browser.new_context = AsyncMock(return_value=fake_context)
    fake_browser.close = AsyncMock()
    fake_pw = MagicMock()
    fake_pw.chromium.launch = AsyncMock(return_value=fake_browser)
    fake_pw.stop = AsyncMock()
    fake_async_pw = MagicMock()
    fake_async_pw.start = AsyncMock(return_value=fake_pw)
    return fake_async_pw, {"pw": fake_pw, "browser": fake_browser, "context": fake_context}


@pytest.fixture
def local_http_server() -> Iterator[str]:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ArgusFixtureHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture
def external_http_server() -> Iterator[str]:
    class _ExternalHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == "/ext-page":
                body = (
                    b"<!doctype html><html><head>"
                    b"<link rel='stylesheet' href='/ext-style.css'>"
                    b"</head><body>"
                    b"<a href='https://third-host.example.invalid/page'>Third</a>"
                    b"<script src='/ext-script.js'></script>"
                    b"</body></html>"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path in ("/ext-style.css", "/ext-script.js"):
                body = b"/* external asset placeholder */"
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ExternalHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://localhost:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()
