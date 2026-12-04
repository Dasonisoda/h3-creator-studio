# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
from collections import namedtuple
from dataclasses import replace

import pytest
from test_agent import config, setup, call
from yuzu_agent.resources import GIB, capacity, guard

Usage = namedtuple('Usage', 'total used free')


def test_capacity_reports_measured_destinations(config, monkeypatch):
    monkeypatch.setattr('yuzu_agent.resources.shutil.disk_usage', lambda p: Usage(100*GIB, 90*GIB, 10*GIB))
    result = capacity(config)
    assert result['can_start']
    assert len(result['volumes']) == 2
    assert result['volumes'][0]['free_gib'] == 10


def test_guard_blocks_writes_but_not_reads_or_pause(config, monkeypatch):
    monkeypatch.setattr('yuzu_agent.resources.shutil.disk_usage', lambda p: Usage(100*GIB, 99*GIB, GIB))
    for name in ['generate_image', 'generate_trial', 'recover_project', 'finish_video', 'select_scene_take']:
        with pytest.raises(ValueError, match='開始しません'):
            guard(config, name, {})
    guard(config, 'studio_status', {})
    guard(config, 'control_project', {'action': 'pause'})
    guard(config, 'retry_scene', {'render': False})


async def test_agent_does_not_ask_approval_or_dispatch_when_disk_low(config, monkeypatch):
    monkeypatch.setattr('yuzu_agent.resources.shutil.disk_usage', lambda p: Usage(100*GIB, 99*GIB, GIB))
    agent, store, mcp, llm, chat = setup(config, call('generate_image', {'prompt': 'test'}))
    await agent.run(chat)
    assert not mcp.calls
    assert not store.snapshot(chat)['approvals']
    assert any('空き容量' in e.get('text','') for e in store.snapshot(chat)['events'])
    store.db.close()


def test_minimum_can_be_configured(config, monkeypatch):
    monkeypatch.setattr('yuzu_agent.resources.shutil.disk_usage', lambda p: Usage(100*GIB, 90*GIB, 10*GIB))
    assert not capacity(replace(config, min_free_gib=20))['can_start']


async def test_capacity_is_rechecked_after_approval(config, monkeypatch):
    free = [10*GIB]
    monkeypatch.setattr('yuzu_agent.resources.shutil.disk_usage', lambda p: Usage(100*GIB, 100*GIB-free[0], free[0]))
    agent, store, mcp, llm, chat = setup(config, call('generate_image', {'prompt': 'test'}))
    async def approve(*args):
        free[0] = GIB
        return None, True
    agent.approval = approve
    await agent.run(chat)
    assert not mcp.calls
    store.db.close()
