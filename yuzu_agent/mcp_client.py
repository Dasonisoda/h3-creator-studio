# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""One owner task keeps MCP/AnyIO contexts in the same task for their entire life."""
import asyncio
import os
from contextlib import suppress

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client



def studio_python(root):
    """studio の仮想環境の Python(Linux / macOS は .venv/bin/python、Windows は .venv\\Scripts\\python.exe)。"""
    win = root / ".venv" / "Scripts" / "python.exe"
    return win if win.is_file() or os.name == "nt" else root / ".venv" / "bin" / "python"

class StudioMCP:
    def __init__(self, config):
        self.config = config
        self.tools = {}
        self.queue = asyncio.Queue()
        self.task = None
        self.error = None
        self.ready = None

    async def start(self):
        self.ready = asyncio.get_running_loop().create_future()
        self.task = asyncio.create_task(self._run())
        try:
            await asyncio.wait_for(asyncio.shield(self.ready), timeout=30)
        except TimeoutError:
            await self.close()
            raise RuntimeError("MCPの起動がタイムアウトしました。") from None

    async def _run(self):
        current = None
        try:
            root = self.config.studio_root
            # Only pass required environment; never pass the agent's LLM API key.
            env = {k: v for k, v in os.environ.items() if k in
                   ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT",
                    "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PATHEXT", "COMSPEC")}     # Windows の Python に要るもの
            env.update(YCS_URL=self.config.studio_url, YCS_LANG="ja")
            params = StdioServerParameters(command=str(studio_python(root)),
                args=[str(root / "agent/mcp_server.py")], cwd=str(root), env=env)
            # Keep protocol diagnostics out of logs; errors exposed below are sanitized.
            with open(os.devnull, "w") as errlog:
                async with stdio_client(params, errlog=errlog) as (reader, writer):
                    async with ClientSession(reader, writer) as session:
                        await session.initialize()
                        result = await session.list_tools()
                        self.tools = {t.name: t.model_dump(by_alias=True, exclude_none=True) for t in result.tools}
                        self.ready.set_result(True)
                        while True:
                            name, args, current = await self.queue.get()
                            if current.cancelled():
                                current = None
                                continue
                            try:
                                result = await session.call_tool(name, args, read_timeout_seconds=180)
                                if not current.done():
                                    current.set_result(result.model_dump(by_alias=True, exclude_none=True))
                            except Exception:
                                if not current.done():
                                    current.set_exception(RuntimeError("MCP応答が得られません。実行結果が不明なため再発注せず状態を確認してください。"))
                            finally:
                                current = None
        except asyncio.CancelledError:
            raise
        except Exception:
            self.error = ("MCPに接続できません。Studio の仮想環境に MCP の部品(mcp)が無いか、[studio] root が違います。"
                          "Studio のフォルダで setup --only agent(Windows は .\\setup.bat --only agent)を実行し、エージェントを再起動してください。")
        finally:
            error = self.error or "MCP接続が終了しました。"
            if not self.ready.done():
                self.ready.set_exception(RuntimeError(error))
            if current is not None and not current.done():
                current.set_exception(RuntimeError(error))
            while not self.queue.empty():
                _, _, future = self.queue.get_nowait()
                if not future.done():
                    future.set_exception(RuntimeError(error))

    async def call(self, name, args):
        if not self.task or self.task.done():
            raise RuntimeError(self.error or "MCPが接続されていません。")
        future = asyncio.get_running_loop().create_future()
        await self.queue.put((name, args, future))
        return await future

    async def close(self):
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
