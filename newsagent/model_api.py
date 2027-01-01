"""Opt-in Chat Completions transport. No project file access, retries or logging."""

import json
import math
import os
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


_PROVIDERS = {
    "deepseek": ("https://api.deepseek.com/chat/completions", "DEEPSEEK_API_KEY"),
    "openai": ("https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY"),
}
_LIMIT = 4 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite number")
    return number


def _object(text):
    if not isinstance(text, str):
        raise ValueError("text required")
    value = json.loads(text, object_pairs_hook=_unique,
                       parse_constant=_finite, parse_float=_finite)
    if not isinstance(value, dict):
        raise ValueError("object required")
    return value


def ask(messages: list[dict], *, provider: str, model: str) -> dict:
    """Send explicit text messages and return reply, actual response model and usage.

    Include a JSON output instruction and an example in the prompt. The caller
    must validate the domain-specific reply schema before using any decisions.
    """
    if not isinstance(provider, str) or provider not in _PROVIDERS:
        raise RuntimeError("模型服务商须为 deepseek 或 openai")
    url, env_name = _PROVIDERS[provider]
    if not isinstance(model, str) or not model.strip():
        raise RuntimeError("缺少模型名称")
    if not isinstance(messages, list) or not messages or any(
        not isinstance(m, dict) or set(m) != {"role", "content"}
        or m["role"] not in ("system", "user", "assistant")
        or not isinstance(m["content"], str) or not m["content"].strip()
        for m in messages
    ):
        raise RuntimeError("只支持含 role 与纯文本 content 的消息列表")
    if not any("json" in m["content"].lower() for m in messages):
        raise RuntimeError("请在提示词中明确要求输出 JSON 对象")
    key = os.environ.get(env_name, "").strip()
    if not key:
        raise RuntimeError(f"未设置 {env_name}")
    if not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise RuntimeError(f"{env_name} 格式异常")
    payload = {
        "model": model.strip(), "messages": messages, "stream": False,
        "response_format": {"type": "json_object"},
    }
    if provider == "deepseek":
        payload.update(thinking={"type": "disabled"}, max_tokens=1000)
    else:
        payload["max_completion_tokens"] = 1800
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key,
    }, method="POST")
    try:
        with build_opener(_NoRedirect()).open(request, timeout=120) as response:
            if response.status != 200:
                raise RuntimeError(f"模型服务返回 HTTP {response.status}")
            raw = response.read(_LIMIT + 1)
    except HTTPError as exc:
        exc.close()
        raise RuntimeError(f"模型服务返回 HTTP {exc.code}") from None
    except (OSError, HTTPException, ValueError):
        raise RuntimeError("模型请求失败或超时，请检查网络与服务状态") from None

    if len(raw) > _LIMIT:
        raise RuntimeError("模型响应超过 4 MiB")
    try:
        result = _object(raw.decode("utf-8"))
        choices = result["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError
        choice = choices[0]
        message = choice["message"]
        if choice["finish_reason"] != "stop" or message["role"] != "assistant":
            raise ValueError
        if message.get("refusal") or message.get("tool_calls"):
            raise ValueError
        actual = result["model"]
        usage = result.get("usage", {})
        if not isinstance(actual, str) or not actual.strip() or not isinstance(usage, dict):
            raise ValueError
        return {"reply": _object(message["content"]), "model": actual, "usage": usage}
    except (ValueError, KeyError, TypeError, RecursionError):
        raise RuntimeError("模型响应不完整、被拒绝或未返回严格 JSON 对象") from None
