from __future__ import annotations

import asyncio

import pytest

from adapters.providers.deepseek import ProviderHTTPError, _content_text
from core.gateway import ModelGateway, describe_provider_error, is_quota_error


def test_strict_route_rejects_unconfigured_provider():
    gateway = ModelGateway()

    async def run():
        async for _event in gateway.stream(
            "aliyun", "qwen-plus", [{"role": "user", "content": "hi"}], strict=True
        ):
            pass

    with pytest.raises(RuntimeError, match="strict route"):
        asyncio.run(run())


def test_describe_provider_error_maps_common_failures():
    assert "API Key" in describe_provider_error(ProviderHTTPError(401, "invalid key"))
    assert "404" in describe_provider_error(ProviderHTTPError(404, "model not found"))
    assert "thinking" in describe_provider_error(ProviderHTTPError(400, "unsupported thinking"))
    assert "tools" in describe_provider_error(ProviderHTTPError(400, "unknown tool_choice"))
    assert "限流" in describe_provider_error(ProviderHTTPError(429, "rate limit"))
    quota_body = '{"error":{"code":"1113","message":"余额不足或无可用资源包,请充值。"}}'
    assert is_quota_error(quota_body) is True
    assert "余额不足" in describe_provider_error(ProviderHTTPError(429, quota_body))
    assert is_quota_error('{"error":{"message":"rate limit"}}') is False


def test_content_text_normalizes_string_parts_and_text_blocks():
    assert _content_text("hello") == "hello"
    assert _content_text([{"type": "text", "text": "a"}, {"type": "output_text", "text": "b"}, "c"]) == "abc"
    assert _content_text({"type": "text", "text": "ignored"}) == ""


def test_describe_provider_error_names_missing_reasoning_content():
    exc = ProviderHTTPError(
        400,
        '{"error":{"message":"The `reasoning_content` in the thinking mode must be passed back to the API."}}',
    )
    assert "reasoning_content" in describe_provider_error(exc)


def test_describe_provider_error_distinguishes_empty_assistant_message():
    exc = ProviderHTTPError(
        400,
        '{"error":{"message":"Invalid assistant message: content, tool_calls or '
        'reasoning_content must be set (request_id: abc)","type":"invalid_request_error",'
        '"code":"invalid_request"}}',
    )
    desc = describe_provider_error(exc)
    assert "空的助手消息" in desc
    assert "思考模式下缺少" not in desc


def test_gateway_reports_primary_error_not_fallback_quota(monkeypatch):
    from configs.models import ProviderConfig
    from core import gateway as gateway_mod

    fake_providers = {
        "deepseek": ProviderConfig(
            name="deepseek",
            base_url="http://primary.invalid",
            models=["deepseek-flash"],
            default_model="deepseek-flash",
            api_key="sk-primary",
        ),
        "zhipu": ProviderConfig(
            name="zhipu",
            base_url="http://fallback.invalid",
            models=["glm-5.3-flash"],
            default_model="glm-5.3-flash",
            api_key="sk-fallback",
        ),
    }
    monkeypatch.setattr(gateway_mod, "PROVIDERS", fake_providers)

    class Primary:
        async def stream(self, *args, **kwargs):
            raise ProviderHTTPError(
                400,
                '{"error":{"message":"The `reasoning_content` in the thinking mode must be passed back to the API."}}',
            )
            yield {}

    class Fallback:
        async def stream(self, *args, **kwargs):
            raise ProviderHTTPError(
                429,
                '{"error":{"code":"1113","message":"余额不足或无可用资源包,请充值。"}}',
            )
            yield {}

    gateway = ModelGateway()
    gateway.providers["deepseek"] = Primary()
    gateway.providers["zhipu"] = Fallback()

    async def run():
        async for _event in gateway.stream(
            "deepseek", "deepseek-flash", [{"role": "user", "content": "hi"}]
        ):
            pass

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(run())
    message = str(excinfo.value)
    assert "reasoning_content" in message
    assert "deepseek/deepseek-flash" in message
    assert "zhipu/glm-5.3-flash" in message
    assert "余额不足" in message
    # The requested provider's error must lead, not the fallback quota error.
    assert message.startswith("思考模式下缺少 reasoning_content")
