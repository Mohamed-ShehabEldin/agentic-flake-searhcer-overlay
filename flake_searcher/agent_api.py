"""Provider adapters. A one-shot child receives a JSON request via stdin, never argv."""
import http.client
import json
import re
import ssl
import sys
import urllib.parse


HOSTS = {"openai": "api.openai.com", "claude": "api.anthropic.com", "deepseek": "api.deepseek.com"}
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,159}")


def model_catalog(provider, items):
    choices = []
    for item in items:
        mid = item.get("model") if provider == "codex" else item.get("id")
        if not isinstance(mid, str) or not MODEL_ID.fullmatch(mid) or item.get("hidden"):
            continue
        ident = mid.lower()
        if provider == "openai":
            if not ident.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "ft:gpt-")):
                continue
            if any(s in ident for s in ("audio", "transcribe", "tts", "realtime", "image", "embedding", "search-preview")):
                continue
            levels = ["low", "medium", "high"] if ident.startswith(("gpt-5", "gpt-6", "o3", "o4")) else []
        elif provider == "claude":
            effort = (item.get("capabilities") or {}).get("effort") or {}
            levels = [key for key in EFFORTS if (effort.get(key) or {}).get("supported")]
            if not levels and effort.get("supported"):
                levels = ["low", "medium", "high"]
        elif provider == "deepseek":
            info = item.get("effort") or {}
            levels = ["none", *info.get("supported_levels", ["low", "high", "max"])]
        elif provider == "codex":
            levels = [v.get("reasoningEffort") for v in item.get("supportedReasoningEfforts", [])]
        else:
            raise ValueError("Unknown provider")
        choices.append(dict(id=mid, default=bool(item.get("isDefault")),
                            effort=[level for level in levels if level in EFFORTS],
                            vision=("image" in item.get("input_modalities", []) if provider == "deepseek"
                                    else "image" in item.get("inputModalities", ["image"]))))
    return sorted(choices, key=lambda c: not c["default"])


def request_json(provider, key, path, payload=None):
    # Direct TLS only. Never follow redirects carrying a provider credential.
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if provider == "claude":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = "Bearer " + key
    conn = http.client.HTTPSConnection(HOSTS[provider], context=ssl.create_default_context(), timeout=75)
    try:
        conn.request("GET" if payload is None else "POST", path,
                     None if payload is None else json.dumps(payload).encode(), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ProviderError(response.status)
        body = response.read(4_000_001)
        if len(body) > 4_000_000:
            raise ValueError()
        return json.loads(body)
    finally:
        conn.close()


class ProviderError(Exception):
    pass


def list_models(provider, key):
    path = "/models" if provider == "deepseek" else "/v1/models"
    results = []
    for _ in range(12):
        data = request_json(provider, key, path)
        results.extend(data["data"])
        if provider != "claude" or not data.get("has_more"):
            break
        path = "/v1/models?" + urllib.parse.urlencode({"after_id": data["last_id"]})
    return model_catalog(provider, results)


def chat_request(provider, model, effort, text, image, schema):
    if not MODEL_ID.fullmatch(model) or (effort and effort not in EFFORTS):
        raise ValueError()
    if provider == "openai":
        content = [{"type": "input_text", "text": text}]
        if image:
            content.append({"type": "input_image", "image_url": "data:image/png;base64," + image})
        body = {"model": model, "store": False, "input": [{"role": "user", "content": content}],
                "text": {"format": {"type": "json_schema", "name": "flake_reply",
                                    "strict": True, "schema": schema}}}
        if effort:
            body["reasoning"] = {"effort": effort}
        return "/v1/responses", body
    # Plain JSON instructions work with Claude models predating structured outputs.
    text += "\nReturn only JSON matching this schema, without markdown.\n" + json.dumps(schema)
    if provider == "claude":
        content = [{"type": "text", "text": text}]
        if image:
            content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image}})
        body = {"model": model, "max_tokens": 4096, "messages": [{"role": "user", "content": content}]}
        if effort:
            body["output_config"] = {"effort": effort}
        return "/v1/messages", body
    if provider != "deepseek":
        raise ValueError()
    content = text
    if image:
        content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
                   {"type": "text", "text": text}]
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"}}
    if effort:
        body["reasoning_effort"] = effort
    return "/chat/completions", body


def read_reply(provider, data):
    if provider == "openai":
        return next(piece["text"] for msg in data["output"] if msg["type"] == "message"
                    for piece in msg["content"] if piece["type"] == "output_text")
    if provider == "claude":
        return next(piece["text"] for piece in data["content"] if piece["type"] == "text")
    return data["choices"][0]["message"]["content"]


def handle(job):
    provider, key = job["provider"], job["key"]
    if job.get("investigation"):
        path = {"openai": "/v1/responses", "claude": "/v1/messages", "deepseek": "/chat/completions"}[provider]
        return {"investigation": request_json(provider, key, path, job["investigation"])}
    if not job.get("text"):
        return {"catalog": list_models(provider, key)}
    path, body = chat_request(provider, job["model"], job["effort"], job["text"], job["image"], job["schema"])
    return {"text": read_reply(provider, request_json(provider, key, path, body))}


if __name__ == "__main__":
    try:
        result = handle(json.load(sys.stdin.buffer))
    except ProviderError as exc:
        result = {"status": exc.args[0]}
    except Exception:
        # Do not echo credentials, prompts, responses or arbitrary server messages.
        result = {"status": 0}
    print(json.dumps(result))
