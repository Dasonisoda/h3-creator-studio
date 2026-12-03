# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import argparse
import asyncio
import json
import os
from contextlib import contextmanager

try:
    import fcntl                      # Linux / macOS
except ImportError:                   # Windows
    fcntl = None
    import msvcrt

from .config import Config
from .llm import LLM
from .mcp_client import StudioMCP


@contextmanager
def instance_lock(config):
    """Do not let a second launch recover the first process's live approvals."""
    config.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (config.data_dir / ".server.lock").open("a+") as lock:
        try:
            if fcntl is not None:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:                                            # Windows: 先頭 1 バイトをロックする(開いている間だけ有効)
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except (BlockingIOError, PermissionError, OSError):
            raise RuntimeError(f"既に起動しています: http://127.0.0.1:{config.port}") from None
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock, fcntl.LOCK_UN)
            else:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


async def doctor(config):
    result = {"model": config.model, "base_url": config.base_url}
    try:
        connection = await LLM(config).check_connection()
        result.update(connection)
        result['llm_ok'] = connection['ok']
    except RuntimeError as exc:
        result["llm_error"] = str(exc)
    mcp = StudioMCP(config)
    try:
        await mcp.start()
        result["mcp_tools"] = len(mcp.tools)
        status = await mcp.call("studio_status", {})
        result["studio_ok"] = not status.get("isError", False)
        result["studio_status"] = status.get("content", [])
    except RuntimeError as exc:
        result["mcp_error"] = str(exc)
    finally:
        await mcp.close()
    print(config.redact(json.dumps(result, ensure_ascii=False, indent=2)))
    return bool(result.get("llm_ok") and result.get("studio_ok"))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="YUZU専用会話エージェント（localhost専用）")
    parser.add_argument("command", nargs="?", choices=["serve", "doctor"], default="serve")
    args = parser.parse_args()
    config = Config.load()
    if args.command == "doctor":
        raise SystemExit(0 if asyncio.run(doctor(config)) else 1)
    import uvicorn
    from .server import create_app
    try:
        with instance_lock(config):
            uvicorn.run(create_app(config), host="127.0.0.1", port=config.port, access_log=False)
    except RuntimeError as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
