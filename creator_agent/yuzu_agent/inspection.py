# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Read-only, bounded technical video checks; not semantic quality judgement."""
import asyncio
import json
import math
import re
import shutil
from urllib.parse import unquote

import httpx


def intervals(log, name, duration):
    result, start = [], None
    for match in re.finditer(r'\b' + name + r'_(start|end):\s*([0-9.]+)', log):
        value = min(duration, max(0, float(match[2])))
        if match[1] == 'start':
            start = value
        elif start is not None:
            result.append({'start': start, 'end': value, 'duration_s': round(value-start, 3)})
            start = None
    if start is not None:
        result.append({'start': start, 'end': duration, 'duration_s': round(duration-start, 3)})
    return result[:100]


async def run(command, timeout=120):
    process = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)
    try:
        output, error = await asyncio.wait_for(process.communicate(), timeout)
        if process.returncode:
            raise ValueError('動画を読み取れませんでした。入力ファイルや対応形式を確認してください。')
        return output.decode(errors='replace'), error.decode(errors='replace')
    except TimeoutError:
        raise ValueError('動画検査の時間上限に達しました。短い動画で確認してください。') from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def inspect_file(source):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise ValueError('動画検査にはffmpegとffprobeが必要です。')
    before = source.stat()
    output, _ = await run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
        '-show_format', '-show_streams', '-of', 'json', str(source)], 15)
    info = json.loads(output)
    duration = float(info.get('format', {}).get('duration', 0))
    if not math.isfinite(duration) or not 0 < duration <= 600:
        raise ValueError('技術検査は長さが確認できる10分以内の動画に対応しています。')
    streams = info.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video'), None)
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), None)
    if not video:
        raise ValueError('動画ストリームがありません。')
    command = ['ffmpeg', '-nostdin', '-hide_banner', '-v', 'info', '-threads', '2',
        '-filter_threads', '2', '-protocol_whitelist', 'file,pipe', '-i', str(source),
        '-map', '0:v:0', '-vf', 'fps=12,scale=320:-2,blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-50dB:d=2']
    if audio:
        command += ['-map', '0:a:0', '-af', 'silencedetect=noise=-45dB:d=0.7']
    command += ['-t', '600', '-f', 'null', '-']
    _, log = await run(command)
    after = source.stat()
    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
        raise ValueError('検査中に動画が更新されました。完了後に検査し直してください。')
    return {'duration_s': duration, 'width': video.get('width'), 'height': video.get('height'),
        'audio_present': bool(audio),
        'black_intervals': intervals(log, 'black', duration),
        'freeze_intervals': intervals(log, 'freeze', duration),
        'silence_intervals': intervals(log, 'silence', duration) if audio else [],
        'thresholds': {'black_min_s': 0.5, 'freeze_min_s': 2, 'silence_min_s': 0.7, 'silence_db': -45,
                       'sample_fps': 12, 'sample_width': 320},
        'scope': '先頭の映像・音声トラックの技術測定。静止・黒画面・無音は演出の可能性もあり不良と断定しない。'
                 '顔・衣装の一貫性、自然な動き、ちらつき、歌詞・口の同期は未判定。'}


async def inspect_media(config, media_id):
    async with httpx.AsyncClient(base_url=config.studio_url, timeout=30, trust_env=False) as client:
        response = await client.get('/api/gallery', params={'kind': 'video', 'limit': 2000})
        response.raise_for_status()
        record = next((x for x in response.json() if x['id'] == media_id), None)
    if not record:
        raise ValueError('検査対象の動画がギャラリーに見つかりません。')
    relative = record.get('url', '').split('?', 1)[0]
    if not relative.startswith('/outputs/'):
        raise ValueError('動画の場所を確認できません。')
    outputs = (config.studio_root / 'outputs').resolve()
    source = (outputs / unquote(relative[len('/outputs/'):])).resolve()
    if not source.is_relative_to(outputs) or not source.is_file():
        raise ValueError('検査対象の動画が見つかりません。')
    return {'media_id': media_id, **await inspect_file(source)}
