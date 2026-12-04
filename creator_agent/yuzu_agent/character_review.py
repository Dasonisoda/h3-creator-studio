# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Present the actual MV reference and scene frames together, without scoring identity."""
import base64
import io

from PIL import Image, ImageOps


async def preview(production, args):
    project = await production.project(args['project_id'], 'mv')
    image_id = (project.get('params') or {}).get('image_id')
    if not image_id:
        raise ValueError('このMVの参照人物画像が確認できません。推測で比較しません。')
    try:
        path = await production.media_file(image_id, 'image')
    except ValueError as exc:
        raise ValueError('参照画像の' + str(exc)) from None
    if path is None:
        raise ValueError('参照画像がギャラリーに見つかりません。')
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
        image.thumbnail((1024, 1024))
        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', quality=90)
    result = await production.mcp.call('preview_scenes', {'project_id': args['project_id'],
        'kind': 'mv', 'scenes': [args['index']], 'frames': 4})
    if result.get('isError'):
        return result
    if not any(c.get('type') == 'image' for c in result.get('content', [])):
        raise ValueError('シーンのフレームがまだ取得できません。参照だけで判定しません。')
    # Deterministic face check from the studio (insightface embeddings), when its tool is installed. The LLM's own eyes are not
    # reliable for identity (2026-12-02: it called a flower reference and a woman's frames "a match"), so the numbers lead.
    face_text = ''
    try:
        fc = await production.mcp_json('check_character', {'project_id': args['project_id'], 'kind': 'mv', 'scenes': [int(args['index'])], 'frames': 6})
        ref_found = bool(fc.get('reference_face_found'))
        scene = next((s for s in fc.get('scenes', []) if s.get('index') == int(args['index'])), None)
        if not ref_found:
            face_text = '【顔照合】参照画像に顔が検出できません。人物の同一性は判定できない（no_reference_face）ので「一致」とは言わないでください。'
        elif scene:
            face_text = (f'【顔照合（insightface、コマごとのcos類似）】verdict={scene.get("verdict")} sim_max={scene.get("sim_max")} '
                         f'sim_mean={scene.get("sim_mean")} 顔のあるコマ={scene.get("found")}/{scene.get("frames")} 複数顔のコマ={scene.get("multi")} '
                         f'（same: {fc.get("thresholds",{}).get("same")}以上 / different: {fc.get("thresholds",{}).get("different")}以下）。'
                         '人物の同一性はこの数値を根拠にしてください。')
    except Exception as exc:      # 道具が無い(503)・失敗 → 目視だけで、同一性は判定保留に
        face_text = f'【顔照合】利用できません（{str(exc)[:120]}）。人物の同一性は判定保留にしてください。'
    return {'content': [{'type': 'text', 'text': f'参照画像ID: {image_id}。最初の画像が実際のMV参照人物画像、次の画像がシーン{args["index"]}の4フレームです。'
        '両方を見て髪型・衣装・構図を比較し、見えない部分は判定保留にしてください。'
        '参照が設定画・複数ポーズの場合は同じ人物の特徴を照合し、背景やポーズの違いだけで不合格にしないでください。'
        + face_text},
        {'type': 'image', 'mimeType': 'image/jpeg', 'data': base64.b64encode(buffer.getvalue()).decode()},
        *result['content']]}
