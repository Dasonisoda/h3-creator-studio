# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Read-only vision comparison and safe completed-project recovery rejection."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path

from yuzu_agent.config import Config
from yuzu_agent.llm import LLM
from yuzu_agent.media import Media
from yuzu_agent.production import Production
from yuzu_agent.store import Store


async def main():
    config = Config.load()
    root = config.data_dir / 'regeneration-verification'
    config = replace(config, data_dir=root)
    store = Store(root)
    media = Media(config, store)
    llm = LLM(config)
    try:
        preview = media.cache / 'comparison.jpg'
        preview.write_bytes((root / 'comparison.jpg').read_bytes())
        asset = media.register(preview)
        answer = await llm.complete([{'role': 'user', 'content': [
            {'type': 'text', 'text': 'これは6秒MVの同じシーンの元テイク（上）と再生成（下）の4フレーム比較です。各行は時間順。顔・衣装・構図・静止フレームの破綻を比較して日本語300字以内でまとめてください。動きの連続性・歌との同期・音声は確認できません。参照画像はここにはないので参照との一致は断定禁止。ツールは使用しないでください。'},
            media.image_part(asset)]}], [])
        review = answer.get('content', '')
        assert review and not answer.get('tool_calls')
        (root / 'vision-review.txt').write_text(review)
        chat = store.new_chat()
        production = Production(config, store, None)
        try:
            await production.call(chat, 'recover_project', {'project_id': 'a5a703cef70b', 'kind': 'mv'})
        except ValueError as exc:
            print('COMPLETED PROJECT RECOVERY REJECTED:', str(exc), flush=True)
        else:
            raise AssertionError('Completed project must not be resubmitted')
        print('VISION COMPARISON:', review, flush=True)
    finally:
        store.db.close()


if __name__ == '__main__':
    asyncio.run(main())
