import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import main


class Launch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        env = patch.dict(os.environ, {"BOT_OWNER_ID": "7"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BOT_MAX", None)
        self.ctx = SimpleNamespace(user_data={}, bot_data={})
        self.update = SimpleNamespace(
            effective_user=SimpleNamespace(id=7),
            callback_query=SimpleNamespace(data="mode:slava", answer=AsyncMock()),
            message=SimpleNamespace(text=""),
            effective_chat=SimpleNamespace(type="private", send_message=AsyncMock()),
        )
        self.screen = self.mock("show_screen", AsyncMock())
        self.batch = self.mock("run_batch", AsyncMock())
        self.mock("proxy_enabled", lambda: False)
        self.mock("message_options", lambda: ([], 15))
        await main.button_callback(self.update, self.ctx)

    def mock(self, name, obj):
        p = patch.object(main, name, obj)
        self.addCleanup(p.stop)
        return p.start()

    async def enter(self, text):
        self.update.message.text = text
        await main.receive_text(self.update, self.ctx)

    async def test_wizard(self):
        buttons = {b.callback_data: b.text for row in main.menu().inline_keyboard for b in row}
        self.assertIn("Квесты Дяди Славы", buttons["mode:slava"])
        for bad in ("8.8.8.8", "host:7777", "8.8.8.8:0", "8.8.8.8:65536", "127.0.0.1:7777"):
            await self.enter(bad)
            self.assertEqual(self.ctx.user_data["step"], "slava_endpoint")
        await self.enter("8.8.8.8:7777")
        for bad in ("0", "6", "50", "-1", "3.5", "пять", "", "1"*200):
            await self.enter(bad)
            self.assertEqual(self.ctx.user_data["step"], "slava_count")
            self.batch.assert_not_called()
        await self.enter("5")
        await self.ctx.bot_data["launch_task"]
        self.batch.assert_awaited_once()
        _, accounts, ip, port, mode, _, tutorial = self.batch.await_args.args
        self.assertEqual((ip, port, mode, tutorial), ("8.8.8.8", 7777, "auto", True))
        self.assertEqual(len(accounts), 5)
        self.assertEqual(len({n.casefold() for n, _ in accounts}), 5)
        for nick, password in accounts:
            self.assertRegex(nick, r"^[A-Za-z]+_[A-Za-z]+$")
            self.assertIsNone(password)
        self.assertEqual(self.ctx.user_data, {})
        await main.button_callback(self.update, self.ctx)
        self.assertEqual(self.ctx.user_data, {"mode": "slava", "step": "slava_endpoint"})

    async def test_owner_limit_and_cancel(self):
        os.environ["BOT_MAX"] = "2"
        await self.enter("8.8.8.8:1")
        await self.enter("3")
        self.batch.assert_not_called()
        self.update.callback_query.data = "menu"
        await main.button_callback(self.update, self.ctx)
        self.assertEqual(self.ctx.user_data, {})
        await self.enter("1")
        self.batch.assert_not_called()

    async def test_one(self):
        os.environ["BOT_MAX"] = "100"
        await self.enter("8.8.8.8:65535")
        await self.enter("6")
        self.batch.assert_not_called()
        await self.enter("1")
        await self.ctx.bot_data["launch_task"]
        self.assertEqual(len(self.batch.await_args.args[1]), 1)
