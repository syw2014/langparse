"""Offline DT-OCR region recognition through a loopback llama-server."""

import base64
import json
import math
import re
from http.client import HTTPConnection, HTTPException
from io import BytesIO

_PROMPTS = {
    "text": "Extract the text in the image.",
    "table": "Parse the table in the image into OTSL.",
    "formula": "Identify the formula in the image and represent it using LATEX format.",
}


class DTClient:
    """Send BGR page crops directly to a local server, without proxies or redirects."""

    def __init__(self, endpoint: str, timeout: float = 180, *, api_key: str | None = None):
        match = re.fullmatch(r"http://(127\.0\.0\.1|localhost|\[::1\]):([0-9]{1,5})/?", endpoint)
        if not match or not 1 <= int(match[2]) <= 65535:
            raise ValueError("DT-OCR requires a loopback endpoint like http://127.0.0.1:8080")
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("DT-OCR timeout must be positive and finite")
        if api_key is not None and not re.fullmatch(r"[!-~]+", api_key):
            raise ValueError("Invalid DT-OCR API key")
        self._api_key = api_key
        self.endpoint = endpoint.rstrip("/")
        self.host = "::1" if match[1] == "[::1]" else "127.0.0.1"
        self.port = int(match[2])
        self.timeout = timeout

    def recognize(self, image, task: str) -> str:
        if task not in _PROMPTS:
            raise ValueError("DT-OCR task must be text, table or formula")
        from PIL import Image

        buf = BytesIO()
        Image.fromarray(image[:, :, ::-1]).save(buf, format="PNG")
        url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        content = [
            {"type": "text", "text": _PROMPTS[task]},
            {"type": "image_url", "image_url": {"url": url}},
        ]
        payload = {
            "messages": [{"role": "user", "content": content}],
            "max_tokens": 3072 if task == "table" else 192,
            "temperature": 0,
            "repeat_penalty": 1.0,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        conn = HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            conn.request(
                "POST",
                "/v1/chat/completions",
                json.dumps(payload),
                headers,
            )
            with conn.getresponse() as response:
                if response.status != 200:
                    raise RuntimeError(f"DT-OCR returned HTTP {response.status}")
                choice = json.load(response)["choices"][0]
                if choice["finish_reason"] != "stop":
                    raise RuntimeError("DT-OCR returned an incomplete result")
                text = choice["message"]["content"]
                if not isinstance(text, str) or not text.strip():
                    raise RuntimeError("DT-OCR returned an empty result")
                return text.strip()
        except (OSError, HTTPException) as exc:
            raise RuntimeError("Could not reach the local DT-OCR server") from exc
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise RuntimeError("Invalid DT-OCR response") from exc
        finally:
            conn.close()
