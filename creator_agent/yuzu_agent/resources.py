# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Measure the actual destination filesystems without scanning or deleting files."""
import shutil

GIB = 1024 ** 3
WRITES_MEDIA = {'generate_image', 'generate_video', 'generate_music', 'generate_speech',
    'generate_trial', 'create_music_video', 'create_short_video', 'retry_scene',
    'recover_project', 'select_scene_take', 'export_edit', 'finish_video', 'upscale_media', 'join_videos',
    'control_project'}


def capacity(config):
    volumes = []
    for label, destination in [('Studio出力', config.studio_root / 'outputs'),
                               ('エージェント作業領域', config.data_dir)]:
        path = destination.resolve()
        while not path.exists() and path != path.parent:
            path = path.parent
        usage = shutil.disk_usage(path)
        volumes.append({'destination': label, 'free_bytes': usage.free,
            'total_bytes': usage.total, 'free_gib': round(usage.free / GIB, 2),
            'minimum_free_gib': config.min_free_gib, 'below_minimum': usage.free < config.min_free_gib * GIB})
    return {'volumes': volumes, 'can_start': not any(v['below_minimum'] for v in volumes),
        'scope': '実測の空き容量と開始前の最低空き容量チェック。完成時の必要量の見積もりではありません。'
                 'モデルの追加ダウンロード量・生成中の増加・他プロセスの書き込みは保証できません。'
                 '同一ディスクの空きを合算しないでください。既に実行中の処理は停止しません。'}


def guard(config, name, args):
    if name not in WRITES_MEDIA:
        return
    if name == 'retry_scene' and args.get('render', True) is False:
        return
    if name == 'control_project' and args.get('action') not in ('resume', 'reassemble'):
        return
    report = capacity(config)
    if not report['can_start']:
        low = [f"{v['destination']}: 空き{v['free_gib']}GiB" for v in report['volumes'] if v['below_minimum']]
        raise ValueError('空き容量が最低'+str(config.min_free_gib)+'GiB未満のため開始しません。'
                         +' / '.join(low)+'。ファイルは自動削除していません。')
