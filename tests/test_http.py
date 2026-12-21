"""HTTP regression tests against an isolated, local instance of the application."""

import json
import os
import re
import socket
import time
import unittest
from http.cookiejar import CookieJar
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from uuid import uuid4

import uvicorn

from app.main import app


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = cls.enterClassContext(TemporaryDirectory())
        cls.enterClassContext(patch.dict(os.environ, {
            "VIDEO_PLATFORM_DATABASE_URL": "",
            "VIDEO_PLATFORM_SQLITE_PATH": str(Path(directory) / "test.sqlite3"),
            "VIDEO_PLATFORM_DEMO_DATA": "1",
            "VIDEO_PLATFORM_DEMO_PLANS": "1",
            "VIDEO_PLATFORM_SECURE_COOKIES": "0",
        }))
        sock = cls.enterClassContext(socket.socket())
        sock.bind(("127.0.0.1", 0))
        cls.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, ws="none"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 10)
        cls.addClassCleanup(setattr, server, "should_exit", True)
        deadline = time.monotonic() + 15
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("Test server failed to start")
            time.sleep(0.02)

    def setUp(self):
        self.client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(self, path, status=200, *, form=None, snapshot=None, account=None, method=None):
        data = urlencode(form).encode() if form is not None else None
        headers = {}
        if snapshot is not None:
            method, data = "PUT", json.dumps(snapshot).encode()
            headers = {"Content-Type": "application/json", "X-Watch-Account": account}
        try:
            result = self.client.open(Request(self.url + path, data, headers, method=method), timeout=10)
        except HTTPError as exc:
            result = exc
        with result:
            body = result.read().decode()
            self.assertEqual(result.status, status, (path, body[:300]))
            return body

    def hidden(self, html, name):
        match = re.search(f'name="{name}" value="([^"]+)"', html)
        self.assertIsNotNone(match, name)
        return match[1]

    def register(self):
        self.credentials = {"email": f"{uuid4().hex}@example.test", "password": "test passphrase"}
        path = "/account/register"
        csrf = self.hidden(self.request(path), "csrf_token")
        return self.request(path, form=dict(self.credentials, csrf_token=csrf))

    def test_public_catalog(self):
        self.request("/")
        self.assertEqual(json.loads(self.request("/api/v1/health")), {"status": "ok"})
        self.assertTrue(json.loads(self.request("/api/v1/catalog/genres")))
        self.assertIn("orbyta", self.request("/catalog?" + urlencode({"q": "Орбіта"})))
        self.assertIn("Орбіта", self.request("/catalog/orbyta"))
        self.request("/catalog/unknown", 404)
        self.request("/api/v1/catalog/videos/unknown", 404)
        self.assertEqual(json.loads(self.request("/api/v1/catalog/videos/orbyta"))["access_tier"], "premium")
        catalog = json.loads(self.request("/api/v1/catalog/videos?tier=free"))
        self.assertTrue(catalog["items"])
        self.assertTrue(all(v["access_tier"] == "free" for v in catalog["items"]))
        items = json.loads(self.request("/api/v1/recommendations"))["items"]
        self.assertTrue(items)
        self.assertTrue(all(item["video"]["access_tier"] == "free" for item in items))

    def test_plan_and_login(self):
        playback = "/catalog/orbyta/playback"
        self.request(playback, 401, method="HEAD")
        profile = self.register()
        csrf = self.hidden(profile, "csrf_token")
        self.request(playback, 403, method="HEAD")
        self.request("/account/demo-plan", 403, form={"tier": "premium"})
        self.request("/account/demo-plan", form={"tier": "premium", "csrf_token": csrf})
        self.request(playback, method="HEAD")
        self.request("/account/logout", form={"csrf_token": csrf})
        self.request("/api/v1/account", 401)
        self.request(playback, 401, method="HEAD")
        login = "/account/login"
        token = self.hidden(self.request(login), "csrf_token")
        self.request(login, form=dict(self.credentials, csrf_token=token))
        self.request(playback, method="HEAD")

    def test_scenario_recalculation(self):
        url = "/scenarios?scenario=buffering&plan=premium&period=4"
        self.assertIn("261,25 грн", self.request(url))
        self.assertIn("281,90 грн", self.request(url + "&stall_minutes=0"))
        self.assertIn("255,49 грн", self.request("/scenarios?scenario=activity_shift&period=4&step_percent=5"))
        self.assertIn("Сума ваг", self.request(url + "&hours_percent=90", 422))
        self.request(url + "&premium_minutes=2000", 422)
        self.request("/scenarios?scenario=missing", 404)

    def test_renewal_from_history(self):
        api = "/api/v1/pricing/quote"
        page = "/account/pricing"
        self.request(api, 401)
        self.request("/api/v1/history", 401)
        profile = self.register()
        self.request("/account/demo-plan", form={"tier": "premium", "csrf_token": self.hidden(profile, "csrf_token")})
        account = json.loads(self.request("/api/v1/account"))
        html = self.request(page)
        fields = {k: self.hidden(html, k) for k in ("tier", "period_end", "price_minor", "csrf_token")}
        self.assertEqual(fields["price_minor"], "24900")
        path = f"/api/v1/history/sessions/{uuid4()}"
        data = {"video_slug": "orbyta", "watched_ms": 8000, "stalled_ms": 2000}
        self.request(path, 409, snapshot=data, account="other")
        for _ in range(2):
            self.request(path, 204, snapshot=data, account=account["id"])
        self.assertIn("Орбіта", self.request("/account/history"))
        self.assertEqual(json.loads(self.request("/api/v1/history"))["metrics"]["sessions"], 1)
        quote = json.loads(self.request(api))["quote"]
        self.assertEqual(quote["breakdown"]["compensation"], "0.15")
        self.request(page + "/renew", 409, form=fields)
        self.assertFalse(json.loads(self.request(api))["recent_renewals"])
        fields["price_minor"] = quote["breakdown"]["price_minor"]
        for _ in range(2):
            self.request(page + "/renew", form=fields)
        result = json.loads(self.request(api))
        self.assertEqual(result["reason"], "next_period_booked")
        self.assertEqual(len(result["recent_renewals"]), 1)
        self.assertEqual(result["recent_renewals"][0]["breakdown"], quote["breakdown"])
        expiry = json.loads(self.request("/api/v1/account"))["subscription_expires_at"]
        self.assertEqual(expiry, account["subscription_expires_at"] + 30 * 86400)
