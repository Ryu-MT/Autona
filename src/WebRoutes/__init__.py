"""The web server's own routes and Socket.IO events, one module per subject. Not
here: /api/v1 (src/AutonaApiV1.py), and /program-state and the connection's own
events (_build_web_app(), src/AutonaWebServer.py).

Each module has one function, ``register(app, ..., WebServer)``, that
_build_web_app() (src/AutonaWebServer.py) calls once with the app it builds:
importing any of them registers nothing (pitfalls #1). `WebServer` is handed
in, not imported, as AutonaWebServer imports these.
"""
