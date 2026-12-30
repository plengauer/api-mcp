"""Compress JSON responses with the best encoding the client accepts.

A tools/list response of these servers is several MB, and the hosting platform
bills every byte sent. Only successful application/json responses are
compressed, so event streams are never buffered and error bodies stay readable.
"""

import asyncio
import gzip

import brotli
import zstandard

MINIMUM_SIZE = 1024


def _zstd(body):
    # HTTP clients need not accept a window above 8 MB (RFC 9659).
    params = zstandard.ZstdCompressionParameters.from_level(
        19, source_size=len(body), window_log=23
    )
    return zstandard.ZstdCompressor(compression_params=params).compress(body)


# Best compression first. zstd 19 gives about the same size as its maximum
# level (22) on a tool list, in less than half the time.
ENCODERS = {
    "zstd": _zstd,
    "br": lambda body: brotli.compress(body, quality=11),
    "gzip": lambda body: gzip.compress(body, compresslevel=9),
}


def choose_encoding(accept_encoding):
    accepted = {}
    for item in accept_encoding.lower().split(","):
        name, *params = [part.strip() for part in item.split(";")]
        quality = 1.0
        for param in params:
            if param.startswith("q="):
                try:
                    quality = float(param[2:])
                except ValueError:
                    quality = 0.0
        accepted[name] = quality
    return next((name for name in ENCODERS if accepted.get(name, 0) > 0), None)


class CompressionMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        encoding = None
        if scope["type"] == "http":
            headers = {name.lower(): value for name, value in scope.get("headers", [])}
            encoding = choose_encoding(
                headers.get(b"accept-encoding", b"").decode("latin-1")
            )
        if encoding is None:
            return await self.app(scope, receive, send)

        start = None
        body = bytearray()

        async def compressing_send(message):
            nonlocal start
            if message["type"] == "http.response.start":
                headers = {
                    name.lower(): value for name, value in message.get("headers", [])
                }
                if (
                    200 <= message["status"] < 300
                    and headers.get(b"content-type", b"").startswith(
                        b"application/json"
                    )
                    and b"content-encoding" not in headers
                ):
                    start = message
                    return
            elif message["type"] == "http.response.body" and start is not None:
                body.extend(message.get("body", b""))
                if message.get("more_body", False):
                    return
                content = bytes(body)
                headers = [
                    (name, value)
                    for name, value in start.get("headers", [])
                    if name.lower() != b"content-length"
                ]
                if len(content) >= MINIMUM_SIZE:
                    # Off the event loop: large bodies take seconds to compress.
                    content = await asyncio.to_thread(ENCODERS[encoding], content)
                    headers.append((b"content-encoding", encoding.encode()))
                headers += [
                    (b"content-length", str(len(content)).encode()),
                    (b"vary", b"Accept-Encoding"),
                ]
                await send({**start, "headers": headers})
                message = {"type": "http.response.body", "body": content}
            await send(message)

        await self.app(scope, receive, compressing_send)
