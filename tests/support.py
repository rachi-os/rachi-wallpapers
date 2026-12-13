import email.message
import io
import shutil
import subprocess
import sys
import tempfile
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def make_image(path, kind="a", comment=None, size="320x180"):
    """Generate a test image with magick. kinds: a (horizontal gradient), b (vertical), dark, light."""
    args = {
        "a": ["gradient:black-white"],
        "b": ["gradient:black-white", "-rotate", "90", "-resize", "320x180!"],
        "plasma": ["-seed", "7", "plasma:fractal"],
        "dark": ["xc:#101820"],
        "light": ["xc:#f0e8d8"],
    }[kind]
    command = ["magick", "-size", size, *args]
    if comment:
        command += ["-set", "comment", comment]
    subprocess.run([*command, str(path)], check=True)
    return Path(path).read_bytes()


def temp_root():
    root = Path(tempfile.mkdtemp(prefix="wall-test-"))
    (root / "sources.toml").write_text("# test list\n", encoding="utf-8")
    return root


def remove(root):
    shutil.rmtree(root, ignore_errors=True)


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class FakeResponse(io.BytesIO):
    def __init__(self, body=b"", headers=None, status=200):
        super().__init__(body)
        self.headers = email.message.Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value
        self.status = status


def http_error(code, headers=None, url="https://x.example/"):
    message = email.message.Message()
    for key, value in (headers or {}).items():
        message[key] = value
    return urllib.error.HTTPError(url, code, "err", message, None)


class ScriptedOpener:
    """urlopen stand-in: each call takes the next scripted answer (a FakeResponse or an exception)."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.urls = []

    def __call__(self, request, timeout=None):
        self.urls.append(request.full_url)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeHttp:
    """Stands in for net.Http at the Fetcher level: routes of url -> bytes, counts every call."""

    max_downloads = 200
    cap_reached = False

    def __init__(self, routes=None, robots=True):
        self.routes = dict(routes or {})
        self.calls = []
        self.robots = robots

        class Throttle:
            notes = []

        self.throttle = Throttle()

    def get(self, url, headers=None, max_bytes=0):
        from wall.errors import NotFoundError
        from wall.net import Response

        self.calls.append(("get", url))
        if url not in self.routes:
            raise NotFoundError(f"not found: {url}")
        body = self.routes[url]
        return Response(200, email.message.Message(), body if isinstance(body, bytes) else body.encode())

    def download(self, url, part_path, max_bytes=0, headers=None):
        from wall.errors import NotFoundError

        self.calls.append(("download", url))
        if url not in self.routes:
            raise NotFoundError(f"not found: {url}")
        Path(part_path).write_bytes(self.routes[url])
        return "image/png"

    def robots_allowed(self, url):
        self.calls.append(("robots", url))
        return self.robots

    def count(self, kind):
        return sum(1 for call in self.calls if call[0] == kind)
