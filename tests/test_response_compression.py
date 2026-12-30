import gzip
import sys
from pathlib import Path

import brotli
import pytest
import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from response_compression import CompressionMiddleware, choose_encoding  # noqa: E402

BODY = b'{"tools": "' + b"x" * 100_000 + b'"}'

DECODERS = {
    "zstd": lambda body: zstandard.ZstdDecompressor().decompress(body),
    "br": brotli.decompress,
    "gzip": gzip.decompress,
}


async def request(
    accept_encoding, content_type=b"application/json", status=200, body=BODY
):
    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", content_type),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body[:10], "more_body": True})
        await send({"type": "http.response.body", "body": body[10:]})

    messages = []

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "headers": [(b"accept-encoding", accept_encoding.encode())],
    }
    await CompressionMiddleware(app)(scope, None, send)
    headers = dict(messages[0]["headers"])
    return headers, b"".join(message.get("body", b"") for message in messages[1:])


@pytest.mark.parametrize(
    "accept_encoding,expected",
    [
        ("gzip, deflate, br, zstd", "zstd"),
        ("gzip, br", "br"),
        ("gzip", "gzip"),
        ("zstd;q=0, gzip", "gzip"),
        ("identity", None),
        ("", None),
    ],
)
def test_choose_encoding(accept_encoding, expected):
    assert choose_encoding(accept_encoding) == expected


@pytest.mark.parametrize("encoding", ["zstd", "br", "gzip"])
async def test_compresses_json(encoding):
    headers, body = await request(encoding)
    assert headers[b"content-encoding"] == encoding.encode()
    assert headers[b"content-length"] == str(len(body)).encode()
    assert headers[b"vary"] == b"Accept-Encoding"
    assert DECODERS[encoding](body) == BODY


@pytest.mark.parametrize(
    "kwargs",
    [
        {"content_type": b"text/event-stream"},
        {"status": 400},
        {"body": b"{}" * 8},
    ],
)
async def test_leaves_other_responses_uncompressed(kwargs):
    headers, body = await request("gzip", **kwargs)
    assert b"content-encoding" not in headers
    assert body == kwargs.get("body", BODY)
