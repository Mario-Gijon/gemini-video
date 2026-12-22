"""In-memory transport for the installed SDK. Never opens a network connection."""
from contextlib import contextmanager
from unittest.mock import patch

import httpx2 as http
from google import genai

SYNTHETIC_KEY = "synthetic-catalog-key"


@contextmanager
def sdk_transport(responses):
    """Run the real client and pager against a finite sequence of responses."""
    original = genai.Client
    requests = []

    def handle(request):
        requests.append((request.method, request.url.host == "generativelanguage.googleapis.com", request.url.path,
                         dict(request.url.params), request.headers.get("x-goog-api-key") == SYNTHETIC_KEY,
                         "key" in request.url.params))
        if len(requests) > len(responses):
            raise AssertionError("Unexpected synthetic request")
        response = responses[len(requests) - 1]
        if isinstance(response, type) and issubclass(response, Exception):
            raise response("synthetic-sensitive-marker", request=request)
        if isinstance(response, tuple):
            return http.Response(response[0], content=response[1])
        return http.Response(response.get("status", 200), json=response["body"])

    def client(**kwargs):
        options = dict(kwargs["http_options"])
        options["client_args"] = {"transport": http.MockTransport(handle), "trust_env": False}
        return original(**{**kwargs, "http_options": options})

    with patch("os.environ", {}), \
         patch("google.genai.Client", side_effect=client), \
         patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")):
        yield requests


def page(*names, token=None):
    body = {"models": [{"name": "models/" + name,
                        "supportedGenerationMethods": ["generateContent"]} for name in names]}
    if token:
        body["nextPageToken"] = token
    return {"body": body}
