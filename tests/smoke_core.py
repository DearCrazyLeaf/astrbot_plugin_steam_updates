"""Run separately from unit stubs inside an isolated real AstrBot image."""

import asyncio
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
from unittest.mock import AsyncMock, patch

from astrbot.core.config.astrbot_config import AstrBotConfig
from astrbot.core.platform.platform import Platform
from astrbot.core.platform.sources.qqofficial.qqofficial_platform_adapter import (
    QQOfficialPlatformAdapter,
)
from astrbot.core.platform.sources.qqofficial_webhook.qo_webhook_adapter import (
    QQOfficialWebhookPlatformAdapter,
)
from astrbot.core.star.context import Context
from astrbot.core.star.filter.command import CommandFilter

root = Path(__file__).resolve().parents[1]
package = types.ModuleType("steam_core_smoke")
package.__path__ = [str(root)]
sys.modules[package.__name__] = package
spec = importlib.util.spec_from_file_location("steam_core_smoke.main", root / "main.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

for name in ("steam_subscriptions", "steam_global_subscriptions"):
    command = CommandFilter("STEAM订阅")
    command.init_handler_md(
        types.SimpleNamespace(handler=getattr(module.SteamUpdatePush, name))
    )
    result = command.validate_and_convert_params(
        ["添加", "游戏", "730", "570"], command.handler_params
    )
    assert result == {"args": "添加 游戏 730 570"}, result
    assert command.validate_and_convert_params([], command.handler_params) == {
        "args": ""
    }

schema = json.loads((root / "_conf_schema.json").read_text())
with tempfile.TemporaryDirectory() as temp:
    path = str(Path(temp) / "config.json")
    config = AstrBotConfig(path, schema=schema)
    assert config["subscription_settings"]["sessions"] == []
    entry = {
        "__template_key": "session",
        "label": "测试会话",
        "umo": "qq:GroupMessage:123",
        "enabled": True,
        "steam_appids": ["730"],
        "workshop_item_ids": [],
        "free_games_mode": "off",
        "message_mode": "card",
    }
    config["subscription_settings"]["sessions"].append(entry)
    config.save_config()
    loaded = AstrBotConfig(path, schema=schema)
    saved = loaded["subscription_settings"]["sessions"][0]
    assert saved["umo"] == entry["umo"] and saved["steam_appids"] == ["730"]
print(
    "real AstrBot import, command argument parsing, template schema and config persistence: PASS"
)


async def check_qq_official_routes(directory):
    config = AstrBotConfig(str(directory / "plugin.json"), schema=schema)
    context = object.__new__(Context)
    context.registered_web_apis = []
    context.astrbot_config_mgr = types.SimpleNamespace(get_conf=lambda _umo: {})
    with patch.object(module.StarTools, "get_data_dir", return_value=directory):
        plugin = module.Main(context, config)
    target = plugin._parse_notify_target("qq-test:GroupMessage:bot_test-group", target_index=1)
    assert target is not None
    for adapter_type in (QQOfficialPlatformAdapter, QQOfficialWebhookPlatformAdapter):
        adapter = object.__new__(adapter_type)
        adapter.config = {"id": "qq-test"}
        adapter.use_markdown_default = True
        adapter._allow_group_proactive_send = True
        adapter._session_scene = {}
        adapter._session_last_message_id = {}
        send = AsyncMock(return_value={"id": "test-receipt"})
        adapter.client = types.SimpleNamespace(
            api=types.SimpleNamespace(post_group_message=send),
        )
        context.platform_manager = types.SimpleNamespace(platform_insts=[adapter])

        cold = await plugin._push_text([target], "test announcement")
        send.assert_not_awaited()
        assert cold.failed == [target] and not cold.succeeded, adapter_type.__name__

        adapter.remember_session_scene("test-group", "group")
        warm = await plugin._push_text([target], "test announcement")
        send.assert_awaited_once()
        assert warm.succeeded == [target] and not warm.failed, adapter_type.__name__
        assert send.await_args.kwargs["group_openid"] == "test-group"
        assert "msg_id" not in send.await_args.kwargs

        adapter._allow_group_proactive_send = False
        adapter.remember_session_message_id("test-group", "test-message")
        passive = await plugin._push_text([target], "test announcement")
        assert passive.succeeded == [target] and send.await_count == 2
        assert send.await_args.kwargs["msg_id"] == "test-message"


with (
    tempfile.TemporaryDirectory() as temp,
    patch.object(Platform, "send_by_session", new=AsyncMock()),
):
    asyncio.run(check_qq_official_routes(Path(temp)))
print("QQ Official and Webhook cold, proactive and cached-message group routes: PASS")
