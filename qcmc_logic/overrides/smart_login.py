"""Local-only Smart Login presentation; never handles passwords or sessions."""

LOGIN_ASSETS = b'<link rel="stylesheet" href="/assets/qcmc_logic/js/smart_login.css?v=11"><script defer src="/assets/qcmc_logic/js/smart_login.js?v=10"></script>'
DESK_ASSET = b'<script defer src="/assets/qcmc_logic/js/smart_login.js?v=10"></script>'


def inject_smart_login(response, request):
    import frappe
    if frappe.local.site != "erp.qcstyro.local" or request.host.split(":", 1)[0].lower() != "erp.qcstyro.local":
        return
    if request.method != "GET" or response.status_code != 200:
        return
    if "text/html" not in response.headers.get("Content-Type", ""):
        return
    path = request.path.rstrip("/")
    if path in ("/login", "/forgot_password"):
        assets = LOGIN_ASSETS
    elif path == "/app" or path.startswith("/app/") or path == "/desk" or path.startswith("/desk/"):
        assets = DESK_ASSET
    else:
        return
    if response.is_streamed or response.direct_passthrough:
        return
    body = response.get_data()
    if b"</head>" not in body or b"/js/smart_login.js" in body:
        return
    response.set_data(body.replace(b"</head>", assets + b"</head>", 1))
    response.headers.pop("ETag", None)
    response.headers["Cache-Control"] = "no-store"
