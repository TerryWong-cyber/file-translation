from unittest.mock import Mock

import pytest
import requests

from file_translation.infrastructure.documents import call_translation_api as client


def test_chat_translation_order_and_parameters(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "MODEL_CHAT_URL", "http://gateway/v1/chat/completions")
    monkeypatch.setattr(client, "MODEL_NAME", "gemma4-26b-a4b")
    monkeypatch.setattr(client, "MODEL_API_KEY", "key")
    monkeypatch.setattr(client, "MODEL_CONCURRENCY", 2)

    def post(url, **kwargs):
        calls.append((url, kwargs))
        text = kwargs["json"]["messages"][0]["content"]
        response = Mock()
        response.json.return_value = {
            "choices": [{"finish_reason": "stop", "message": {"content": text}}]
        }
        return response

    monkeypatch.setattr(client.requests, "post", post)
    assert client.call_inference_api_v2(
        "Translate: ", ["one", "two"], max_new_tokens=123, batch_size=2
    ) == ["Translate: one", "Translate: two"]
    for url, kwargs in calls:
        body = kwargs["json"]
        assert url == "http://gateway/v1/chat/completions"
        assert kwargs["headers"] == {"Authorization": "Bearer key"}
        assert body["model"] == "gemma4-26b-a4b" and body["max_tokens"] == 123
        assert body["enable_thinking"] is False and body["stream"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{"finish_reason": "length", "message": {"content": "partial"}}]},
        {"choices": [{"finish_reason": "stop", "message": {"content": " "}}]},
    ],
)
def test_invalid_results_fail_batch(monkeypatch, payload):
    response = Mock()
    response.json.return_value = payload
    monkeypatch.setattr(client.requests, "post", Mock(return_value=response))
    with pytest.raises(RuntimeError):
        client.call_inference_api_v2("translate ", ["hello"])


def test_timeout_fails_batch(monkeypatch):
    monkeypatch.setattr(client.requests, "post", Mock(side_effect=requests.Timeout()))
    with pytest.raises(RuntimeError, match="service unavailable"):
        client.call_inference_api_v2("translate ", ["hello"])
