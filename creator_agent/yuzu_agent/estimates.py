# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Explicit-reference estimates, never a promise of total disk or wall time."""
import math
import statistics
from urllib.parse import unquote


def estimate(config, project, args):
    duration = float(args['duration_s'])
    if not math.isfinite(duration) or not 0 < duration <= 3600:
        raise ValueError('見積もりの尺は0秒超・3600秒以下にしてください。')
    params = project.get('params', {})
    settings = {k: params.get(k) for k in ('quality', 'aspect', 'lipsync')}
    mismatches = [k for k, value in settings.items() if value != args[k]]
    result = {'reference_project_id': args['reference_project_id'], 'target_duration_s': duration,
        'reference_settings': settings, 'render_estimate_s': None, 'final_video_estimate_bytes': None,
        'settings_match': not mismatches,
        'scope': '参照制作の同じ画質・画角・リップシンク設定を前提に尺で比例計算した参考値。'
                 '現在のGPU負荷・モデル・ソフトウェア設定の一致は未確認。'
                 '分析・LLM・モデル読込・待ち行列・結合・再生成の時間は含まず、完了時刻ではありません。'
                 'サイズは完成MP4のみ。中間ファイル・テイク保存・モデルダウンロードを含む必要総容量は不明。'}
    if mismatches:
        return {**result, 'reason': '参照と異なる設定のため数値を推定しません: '+', '.join(mismatches)}
    rates = []
    for scene in project.get('scenes', []):
        length = float(scene.get('end', 0))-float(scene.get('start', 0))
        elapsed = float(scene.get('elapsed_s') or 0)
        if scene.get('status') == 'done' and length > 0 and elapsed > 0 and math.isfinite(elapsed/length):
            rates.append(elapsed/length)
    result['sample_scene_count'] = len(rates)
    if rates:
        result['render_estimate_s'] = {'median': round(statistics.median(rates)*duration, 1),
            'observed_rate_min': round(min(rates)*duration, 1),
            'observed_rate_max': round(max(rates)*duration, 1)}
        result['range_note'] = '区間は観測済みシーン速度の最小・最大を尺に適用した値で、予測の保証範囲ではありません。'
    output = project.get('output') or {}
    relative = output.get('url', '').split('?', 1)[0]
    source_duration = float(output.get('duration_s') or 0)
    if relative.startswith('/outputs/') and source_duration > 0:
        outputs = (config.studio_root/'outputs').resolve()
        path = (outputs/unquote(relative[len('/outputs/'):])).resolve()
        if path.is_relative_to(outputs) and path.is_file():
            result['reference_final_bytes'] = path.stat().st_size
            result['final_video_estimate_bytes'] = round(path.stat().st_size/source_duration*duration)
    if not rates:
        result['reason'] = '完了シーンの生成時間実績がないため時間は不明です。'
    return result
