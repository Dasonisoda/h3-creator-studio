# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import shutil
import subprocess

import pytest

from yuzu_agent.inspection import intervals, inspect_file
from yuzu_agent.production import LOCAL_READ, SCHEMAS


def test_interval_parser_including_open_tail():
    log = 'black_start:0 black_end:1.25 black_duration:1.25\nblack_start:4'
    assert intervals(log, 'black', 5) == [
        {'start': 0, 'end': 1.25, 'duration_s': 1.25},
        {'start': 4, 'end': 5, 'duration_s': 1}]
    assert not intervals('silence_start: 0', 'black', 5)


def test_tool_is_read_only_and_accepts_only_registered_id():
    assert 'inspect_video' in LOCAL_READ
    assert set(SCHEMAS['inspect_video'][1]['properties']) == {'media_id'}


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg required')
@pytest.mark.parametrize('silent', [True, False])
async def test_real_black_static_video_and_audio(tmp_path, silent):
    path = tmp_path / 'fixture.mp4'
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'color=black:s=160x90:r=24:d=3']
    if silent:
        command += ['-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono', '-t', '3', '-c:a', 'aac']
    command += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path)]
    subprocess.run(command, check=True, capture_output=True)
    before = path.read_bytes()
    result = await inspect_file(path)
    assert result['audio_present'] is silent
    assert result['black_intervals'][0]['duration_s'] > 2.5
    assert result['freeze_intervals'][0]['duration_s'] > 2.5
    assert bool(result['silence_intervals']) is silent
    assert path.read_bytes() == before


async def test_audio_only_is_rejected(tmp_path):
    path = tmp_path / 'audio.wav'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'anullsrc=r=8000:cl=mono', '-t', '1', str(path)], check=True, capture_output=True)
    with pytest.raises(ValueError, match='動画ストリーム'):
        await inspect_file(path)
