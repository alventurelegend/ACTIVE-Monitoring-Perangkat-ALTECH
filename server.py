import ipaddress
import hmac
import json
import logging
import os
import platform
import re
import secrets
import subprocess
import threading
import time
import uuid
from http.cookies import CookieError, SimpleCookie
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse


ROOT = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT / "frontend"
DEVICES_FILE = ROOT / "data" / "devices.json"
POLL_INTERVAL_SECONDS = 1
MIN_POLL_INTERVAL_SECONDS = 1
MAX_POLL_INTERVAL_SECONDS = 60
HISTORY_LIMIT = 60
LOSS_WINDOW = 20
LATENCY_PATTERN = re.compile(r"(?:time|waktu)[=<]\s*([\d.,]+)\s*ms", re.IGNORECASE)
AUTH_USERNAME = os.environ.get("MONITOR_USERNAME", "alga")
AUTH_PASSWORD = os.environ.get("MONITOR_PASSWORD", "alga5y6y7")
SESSION_COOKIE = "network_monitor_session"
SESSION_TTL = 12 * 60 * 60


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def extract_latency_ms(output):
    match = LATENCY_PATTERN.search(output)
    if not match:
        return None
    value = match.group(1).replace(",", ".")
    try:
        return float(value)
    except ValueError:
        return None


def ping_command(ip):
    if platform.system().lower() == "windows":
        return ["ping", "-n", "1", "-w", "800", ip]
    return ["ping", "-c", "1", "-W", "1", ip]


def ping_device(ip):
    result = subprocess.run(
        ping_command(ip),
        capture_output=True,
        text=True,
        timeout=1.5,
        check=False,
    )
    output = result.stdout + result.stderr
    return result.returncode == 0, extract_latency_ms(output), output


def summarize_ping_output(output, online):
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if online:
        return next(
            (line for line in lines if LATENCY_PATTERN.search(line)),
            "Ping berhasil, latensi tidak terbaca.",
        )
    return next(
        (
            line
            for line in lines
            if any(word in line.lower() for word in ("timed out", "unreachable", "tidak dapat"))
        ),
        "Request timed out.",
    )


def credentials_match(username, password):
    return (
        isinstance(username, str)
        and isinstance(password, str)
        and hmac.compare_digest(username.encode("utf-8"), AUTH_USERNAME.encode("utf-8"))
        and hmac.compare_digest(password.encode("utf-8"), AUTH_PASSWORD.encode("utf-8"))
    )


class SessionStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._sessions = {}

    def create(self):
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = time.monotonic()
            self._sessions = {
                session: expires_at
                for session, expires_at in self._sessions.items()
                if expires_at > now
            }
            self._sessions[token] = now + SESSION_TTL
        return token

    def token_from_cookie(self, cookie_header):
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except CookieError:
            return None
        session = cookie.get(SESSION_COOKIE)
        if session is None:
            return None
        token = session.value
        with self._lock:
            expires_at = self._sessions.get(token)
            if expires_at is None:
                return None
            if expires_at <= time.monotonic():
                del self._sessions[token]
                return None
        return token

    def revoke(self, token):
        if token is None:
            return
        with self._lock:
            self._sessions.pop(token, None)


class DeviceMonitor:
    def __init__(self, storage_path):
        self.storage_path = storage_path
        self.settings_path = storage_path.with_name("settings.json")
        self._lock = threading.RLock()
        self._devices = {}
        self._workers = {}
        self._terminal = []
        self._poll_interval_seconds = POLL_INTERVAL_SECONDS
        self._load()
        self._load_settings()
        for device_id in list(self._devices):
            self._start_worker(device_id)

    def _load_settings(self):
        if not self.settings_path.exists():
            return
        with self.settings_path.open("r", encoding="utf-8") as file:
            settings = json.load(file)
        if not isinstance(settings, dict):
            raise ValueError("settings.json must contain a JSON object")
        self._poll_interval_seconds = self._validate_poll_interval(
            settings.get("poll_interval_seconds", POLL_INTERVAL_SECONDS)
        )

    @staticmethod
    def _validate_poll_interval(seconds):
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, int)
            or not MIN_POLL_INTERVAL_SECONDS <= seconds <= MAX_POLL_INTERVAL_SECONDS
        ):
            raise ValueError(
                "Interval ping harus berupa bilangan bulat antara "
                f"{MIN_POLL_INTERVAL_SECONDS} dan {MAX_POLL_INTERVAL_SECONDS} detik."
            )
        return seconds

    def poll_interval_seconds(self):
        with self._lock:
            return self._poll_interval_seconds

    def set_poll_interval_seconds(self, seconds):
        seconds = self._validate_poll_interval(seconds)
        with self._lock:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = self.settings_path.with_suffix(".tmp")
            with temporary_path.open("w", encoding="utf-8") as file:
                json.dump({"poll_interval_seconds": seconds}, file, indent=2)
            temporary_path.replace(self.settings_path)
            self._poll_interval_seconds = seconds
            return seconds

    def _load(self):
        if not self.storage_path.exists():
            return
        with self.storage_path.open("r", encoding="utf-8") as file:
            saved_devices = json.load(file)
        if not isinstance(saved_devices, list):
            raise ValueError("devices.json must contain a JSON array")

        for saved in saved_devices:
            ip = str(ipaddress.ip_address(saved["ip"]))
            name = str(saved["name"]).strip()
            device_id = str(saved["id"])
            if not name or not device_id:
                continue
            self._devices[device_id] = self._new_device(device_id, name, ip)

    def _new_device(self, device_id, name, ip):
        return {
            "id": device_id,
            "name": name,
            "ip": ip,
            "status": "checking",
            "latency_ms": None,
            "jitter_ms": None,
            "packet_loss_percent": None,
            "last_check": None,
            "history": [],
            "_last_latency": None,
        }

    def _save(self):
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        devices = [
            {"id": device["id"], "name": device["name"], "ip": device["ip"]}
            for device in self._devices.values()
        ]
        temporary_path = self.storage_path.with_suffix(".tmp")
        with temporary_path.open("w", encoding="utf-8") as file:
            json.dump(devices, file, ensure_ascii=False, indent=2)
        temporary_path.replace(self.storage_path)

    def _start_worker(self, device_id):
        stop_event = threading.Event()
        worker = threading.Thread(
            target=self._monitor_device,
            args=(device_id, stop_event),
            name="ping-" + device_id,
            daemon=True,
        )
        self._workers[device_id] = (stop_event, worker)
        worker.start()

    def _monitor_device(self, device_id, stop_event):
        while not stop_event.is_set():
            started = time.monotonic()
            with self._lock:
                device = self._devices.get(device_id)
                if device is None:
                    return
                ip = device["ip"]

            try:
                online, latency, output = ping_device(ip)
            except (OSError, subprocess.SubprocessError):
                logging.exception("Ping failed for %s", ip)
                online, latency, output = False, None, ""

            with self._lock:
                device = self._devices.get(device_id)
                if device is None:
                    return
                previous_latency = device["_last_latency"]
                device["status"] = "online" if online else "offline"
                device["latency_ms"] = latency if online else None
                device["jitter_ms"] = (
                    abs(latency - previous_latency)
                    if online and latency is not None and previous_latency is not None
                    else None
                )
                if online and latency is not None:
                    device["_last_latency"] = latency
                device["last_check"] = timestamp()
                device["history"].append(
                    {"time": device["last_check"], "latency_ms": latency if online else None}
                )
                device["history"] = device["history"][-HISTORY_LIMIT:]
                recent = device["history"][-LOSS_WINDOW:]
                device["packet_loss_percent"] = (
                    round(sum(sample["latency_ms"] is None for sample in recent) / len(recent) * 100)
                    if recent
                    else None
                )
                self._terminal.append(
                    {
                        "time": device["last_check"],
                        "device_name": device["name"],
                        "ip": ip,
                        "command": " ".join(ping_command(ip)),
                        "result": summarize_ping_output(output, online),
                        "online": online,
                    }
                )
                self._terminal = self._terminal[-30:]

            with self._lock:
                poll_interval_seconds = self._poll_interval_seconds
            remaining = poll_interval_seconds - (time.monotonic() - started)
            stop_event.wait(max(0, remaining))

    def list_devices(self):
        with self._lock:
            return [
                {
                    key: list(value) if key == "history" else value
                    for key, value in device.items()
                    if not key.startswith("_")
                }
                for device in self._devices.values()
            ]

    def terminal_history(self):
        with self._lock:
            return [dict(entry) for entry in self._terminal]

    def add_device(self, name, ip):
        name = name.strip()
        if not name or len(name) > 50:
            raise ValueError("Nama perangkat wajib diisi (maksimal 50 karakter).")
        try:
            ip = str(ipaddress.ip_address(ip.strip()))
        except ValueError as error:
            raise ValueError("Masukkan alamat IPv4 atau IPv6 yang valid.") from error

        with self._lock:
            if any(device["ip"] == ip for device in self._devices.values()):
                raise ValueError("Alamat IP tersebut sudah terdaftar.")
            device_id = str(uuid.uuid4())
            self._devices[device_id] = self._new_device(device_id, name, ip)
            try:
                self._save()
            except OSError:
                del self._devices[device_id]
                raise
            self._start_worker(device_id)
            return device_id

    def remove_device(self, device_id):
        with self._lock:
            if device_id not in self._devices:
                return False
            self._devices.pop(device_id)
            worker = self._workers.pop(device_id, None)
            if worker:
                worker[0].set()
            self._save()
            return True


monitor = DeviceMonitor(DEVICES_FILE)
sessions = SessionStore()


class RequestHandler(BaseHTTPRequestHandler):
    def _send_json(self, status, data, headers=None):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, filename, content_type):
        content = (FRONTEND_DIR / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _session_token(self):
        return sessions.token_from_cookie(self.headers.get("Cookie", ""))

    def _require_auth(self):
        if self._session_token() is not None:
            return True
        self._send_json(401, {"error": "Silakan login untuk melanjutkan."})
        return False

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/login":
            if self._session_token() is not None:
                self._redirect("/")
            else:
                self._serve_static("login.html", "text/html; charset=utf-8")
        elif path == "/css/login.css":
            self._serve_static("css/login.css", "text/css; charset=utf-8")
        elif path == "/js/login.js":
            self._serve_static("js/login.js", "text/javascript; charset=utf-8")
        elif path == "/assets/altech-logo.png":
            self._serve_static("assets/altech-logo.png", "image/png")
        elif path == "/assets/favicon.svg":
            self._serve_static("assets/favicon.svg", "image/svg+xml")
        elif path == "/":
            if self._session_token() is not None:
                self._serve_static("index.html", "text/html; charset=utf-8")
            else:
                self._redirect("/login")
        elif path == "/api/devices" and self._require_auth():
            self._send_json(
                200,
                {
                    "devices": monitor.list_devices(),
                    "terminal": monitor.terminal_history(),
                    "poll_interval_seconds": monitor.poll_interval_seconds(),
                },
            )
        elif path == "/css/styles.css":
            self._serve_static("css/styles.css", "text/css; charset=utf-8")
        elif path == "/js/app.js":
            self._serve_static("js/app.js", "text/javascript; charset=utf-8")
        elif path != "/api/devices":
            self._send_json(404, {"error": "Halaman tidak ditemukan."})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/login":
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
                if content_length <= 0 or content_length > 4096:
                    raise ValueError("Ukuran data permintaan tidak valid.")
                payload = json.loads(self.rfile.read(content_length))
                if not isinstance(payload, dict):
                    raise ValueError("Data login tidak valid.")
                username = payload.get("username")
                password = payload.get("password")
            except (ValueError, json.JSONDecodeError) as error:
                self._send_json(400, {"error": str(error)})
                return
            if not credentials_match(username, password):
                self._send_json(401, {"error": "Username atau password salah."})
                return
            token = sessions.create()
            cookie = (
                f"{SESSION_COOKIE}={token}; Path=/; Max-Age={SESSION_TTL}; "
                "HttpOnly; SameSite=Strict"
            )
            self._send_json(200, {"authenticated": True}, {"Set-Cookie": cookie})
            return
        if path == "/api/logout":
            sessions.revoke(self._session_token())
            cookie = f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"
            self._send_json(200, {"authenticated": False}, {"Set-Cookie": cookie})
            return
        if path not in ("/api/devices", "/api/settings"):
            self._send_json(404, {"error": "Endpoint tidak ditemukan."})
            return
        if not self._require_auth():
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length <= 0 or content_length > 4096:
                raise ValueError("Ukuran data permintaan tidak valid.")
            payload = json.loads(self.rfile.read(content_length))
            if not isinstance(payload, dict):
                raise ValueError("Data permintaan tidak valid.")
        except (ValueError, json.JSONDecodeError) as error:
            self._send_json(400, {"error": str(error)})
            return

        if path == "/api/settings":
            try:
                poll_interval_seconds = monitor.set_poll_interval_seconds(
                    payload.get("poll_interval_seconds")
                )
            except ValueError as error:
                self._send_json(400, {"error": str(error)})
                return
            except OSError:
                logging.exception("Could not save monitor settings")
                self._send_json(500, {"error": "Pengaturan interval ping gagal disimpan."})
                return
            self._send_json(200, {"poll_interval_seconds": poll_interval_seconds})
            return

        try:
            device_id = monitor.add_device(
                str(payload.get("name", "")),
                str(payload.get("ip", "")),
            )
        except (ValueError, json.JSONDecodeError) as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError:
            logging.exception("Could not save device list")
            self._send_json(500, {"error": "Daftar perangkat gagal disimpan."})
            return
        self._send_json(201, {"id": device_id})

    def do_DELETE(self):
        path = unquote(urlparse(self.path).path)
        prefix = "/api/devices/"
        if not path.startswith(prefix):
            self._send_json(404, {"error": "Endpoint tidak ditemukan."})
            return
        if not self._require_auth():
            return
        try:
            removed = monitor.remove_device(path[len(prefix):])
        except OSError:
            logging.exception("Could not save device list")
            self._send_json(500, {"error": "Daftar perangkat gagal disimpan."})
            return
        if not removed:
            self._send_json(404, {"error": "Perangkat tidak ditemukan."})
            return
        self._send_json(200, {"deleted": True})

    def log_message(self, format_string, *args):
        logging.info("%s - %s", self.address_string(), format_string % args)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = ThreadingHTTPServer(("127.0.0.1", 8765), RequestHandler)
    logging.info("Network monitor running at http://127.0.0.1:8765")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logging.info("Stopping network monitor")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
