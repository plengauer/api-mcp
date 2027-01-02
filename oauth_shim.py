"""Offer OAuth to clients that cannot send a bearer token of their own.

Such clients enter the token as the OAuth client secret. flask-oauth2bearer is a
Flask extension and these servers are ASGI apps, so a small Flask app holding
only the OAuth endpoints runs in front of the MCP app.
"""

import os
from urllib.parse import parse_qs

from a2wsgi import WSGIMiddleware
from flask import Flask
from flask_oauth2bearer import install
from werkzeug.middleware.proxy_fix import ProxyFix

MCP_PATHS = ("/mcp", "/mcp/")


def _flask_app():
    app = Flask(__name__)
    install(app)

    # Only requests without a token are routed here. The 401 is what makes a
    # client start the OAuth flow; install() adds the WWW-Authenticate header.
    def unauthorized():
        return {"error": "unauthorized"}, 401

    for path in MCP_PATHS:
        app.add_url_rule(path, path, unauthorized, methods=["GET", "POST", "DELETE"])
    # TLS ends in front of the container, so take scheme and host as forwarded.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
    return app


def _has_token(scope):
    if any(
        name.lower() == b"authorization" and value for name, value in scope["headers"]
    ):
        return True
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    return bool(query.get("authorization") or os.environ.get("HTTP_AUTHORIZATION"))


class OAuthShim:
    def __init__(self, app):
        self.app = app
        self.oauth = WSGIMiddleware(_flask_app())

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._is_for_shim(scope):
            return await self.oauth(scope, receive, send)
        await self.app(scope, receive, send)

    @staticmethod
    def _is_for_shim(scope):
        path = scope["path"]
        if path.startswith(("/.well-known/oauth-", "/oauth2bearer/")):
            return True
        # OPTIONS is a CORS preflight, which never carries credentials
        return (
            path in MCP_PATHS and scope["method"] != "OPTIONS" and not _has_token(scope)
        )
