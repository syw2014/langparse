import base64
import json
from io import BytesIO
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from langparse.engines.pdf.dtocr_client import DTClient


@pytest.mark.parametrize(
    "endpoint",
    ["http://example.org:80", "http://127.0.0.1:8080@host:80", "http://localhost:65536"],
)
def test_loopback_only(endpoint):
    with pytest.raises(ValueError, match="loopback"):
        DTClient(endpoint)


def _recognize(connection, response_body, status=200):
    response = BytesIO(json.dumps(response_body).encode())
    response.status = status
    connection.return_value.getresponse.return_value = response
    crop = np.array([[[10, 20, 30]]], dtype=np.uint8)
    return DTClient("http://localhost:8888/", timeout=3, api_key="sample").recognize(crop, "table")


@patch("langparse.engines.pdf.dtocr_client.HTTPConnection")
def test_recognize_local_bgr_crop(connection):
    choice = {"finish_reason": "stop", "message": {"content": " <fcel>金额<nl> "}}
    assert _recognize(connection, {"choices": [choice]}) == "<fcel>金额<nl>"
    connection.assert_called_once_with("127.0.0.1", 8888, timeout=3)
    method, path, body, headers = connection.return_value.request.call_args.args
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert headers["Authorization"] == "Bearer sample"
    prompt, image = json.loads(body)["messages"][0]["content"]
    assert "OTSL" in prompt["text"]
    png = base64.b64decode(image["image_url"]["url"].split(",")[1])
    assert Image.open(BytesIO(png)).getpixel((0, 0)) == (30, 20, 10)


@pytest.mark.parametrize(
    "status, choice, error",
    [
        (307, {}, "HTTP 307"),
        (200, {"finish_reason": "length", "message": {"content": "38"}}, "incomplete"),
        (200, {"finish_reason": "stop", "message": {"content": " "}}, "empty"),
        (200, {}, "Invalid"),
    ],
)
def test_unusable_response(status, choice, error):
    with patch("langparse.engines.pdf.dtocr_client.HTTPConnection") as connection:
        with pytest.raises(RuntimeError, match=error):
            _recognize(connection, {"choices": [choice]}, status)
        connection.return_value.request.assert_called_once()
        connection.return_value.close.assert_called_once()
