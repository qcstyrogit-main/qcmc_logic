"""Opt-in Smart Login presentation; never handles passwords or sessions."""
from qcmc_logic.smart_login_config import smart_login_enabled

MARKER = b'<meta name="qcmc-smart-login" content="enabled">'
LOGIN_CSS = b'<link rel="stylesheet" href="/assets/qcmc_logic/js/smart_login.css?v=12">'
SMART_JS = b'<script defer src="/assets/qcmc_logic/js/smart_login.js?v=12"></script>'


def inject_smart_login(response, request):
    if not smart_login_enabled():
        return
    if request.method != "GET" or response.status_code != 200:
        return
    if "text/html" not in response.headers.get("Content-Type", ""):
        return
    path = request.path.rstrip("/")
    auth = path in ("/login", "/forgot_password")
    desk = path == "/app" or path.startswith("/app/") or path == "/desk" or path.startswith("/desk/")
    if not (auth or desk) or response.is_streamed or response.direct_passthrough:
        return
    body = response.get_data()
    if b"</head>" not in body:
        return
    assets = b""
    if b'name="qcmc-smart-login"' not in body:
        assets += MARKER
    if auth and b"/js/smart_login.css" not in body:
        assets += LOGIN_CSS
    if b"/js/smart_login.js" not in body:
        assets += SMART_JS
    if assets:
        response.set_data(body.replace(b"</head>", assets + b"</head>", 1))
        response.headers.pop("ETag", None)
    response.headers["Cache-Control"] = "no-store"
