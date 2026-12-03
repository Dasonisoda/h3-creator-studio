# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Explicit, opt-in GPU integration probe. Never targets the user's original MV.

Run only for the disposable six-second project created for this verification.
Completed stages are recorded so rerunning never silently repeats generation.
"""
import asyncio
import base64
import hashlib
import json
from pathlib import Path

from yuzu_agent.config import Config
from yuzu_agent.mcp_client import StudioMCP

PROJECT = 'a5a703cef70b'
ROOT = Path(__file__).resolve().parents[1] / 'data' / 'regeneration-verification'


def unpack(result):
    if result.get('isError'):
        raise RuntimeError('Studio rejected the verification operation')
    return json.loads(next(c['text'] for c in result['content'] if c['type'] == 'text'))


async def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    report = ROOT / 'report.json'
    state = json.loads(report.read_text()) if report.exists() else {'project_id': PROJECT}
    if state.get('adopted'):
        print('Verification already completed; no operations replayed:', report)
        return
    mcp = StudioMCP(Config.load())
    await mcp.start()

    def save():
        report.write_text(json.dumps(state, ensure_ascii=False, indent=2))

    async def call(name, **args):
        return unpack(await mcp.call(name, args))

    async def wait():
        for _ in range(90):
            p = await call('wait_for_project', project_id=PROJECT, kind='mv', timeout_s=45)
            print('PROJECT', p['state'], p.get('message'), flush=True)
            if p['state'] == 'completed':
                assert len(p['scenes']) == 1, 'Expected exactly one scene'
                return p
            if p['state'] in ('failed', 'cancelled', 'paused'):
                raise RuntimeError('Verification project stopped; inspect before retrying')
        raise RuntimeError('Timed out; generation was not resubmitted')

    def digest(p):
        return hashlib.sha256(Path(p['output']['file']).read_bytes()).hexdigest()

    try:
        p = await wait()
        if 'original' not in state:
            takes = await call('list_scene_takes', project_id=PROJECT, kind='mv', index=1)
            state['original'] = {'project': p, 'takes': takes, 'sha256': digest(p)}
            save()
        if not state.get('retry_submitted'):
            # Persist intent first: an uncertain result must never be replayed.
            state['retry_submitted'] = True
            save()
            await call('retry_scene', project_id=PROJECT, kind='mv', index=1, seed=20261203, render=True)
        p = await wait()
        takes = await call('list_scene_takes', project_id=PROJECT, kind='mv', index=1)
        if 'regenerated' not in state:
            state['regenerated'] = {'project': p, 'takes': takes, 'sha256': digest(p)}
            save()
        takes = state['regenerated']['takes']
        old = state['original']['takes']['active_take_id']
        new = takes['active_take_id']
        assert old != new and len(takes['takes']) >= 2
        comparison = await mcp.call('list_scene_takes', {'project_id': PROJECT,
            'kind': 'mv', 'index': 1, 'preview_ids': [old, new], 'frames': 4})
        assert not comparison.get('isError')
        image = next(c for c in comparison['content'] if c['type'] == 'image')
        (ROOT / 'comparison.jpg').write_bytes(base64.b64decode(image['data']))
        # Only this disposable project's selection is changed. Verify both directions.
        for label, take, expected in [('restored', old, state['original']['sha256']),
                                       ('adopted', new, state['regenerated']['sha256'])]:
            await call('select_scene_take', project_id=PROJECT, kind='mv', index=1, take_id=take)
            p = await wait()
            actual = await call('list_scene_takes', project_id=PROJECT, kind='mv', index=1)
            assert actual['active_take_id'] == take
            assert digest(p) == expected, 'Assembled video did not match the selected take'
            state[label] = {'active_take_id': take, 'sha256': digest(p), 'project': p}
            save()
        print('REGENERATION / COMPARISON / RESTORE / ADOPT / ASSEMBLY OK', flush=True)
        print('Report saved:', report, flush=True)
    finally:
        await mcp.close()


if __name__ == '__main__':
    asyncio.run(main())
