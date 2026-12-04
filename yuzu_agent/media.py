# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import base64
import json
import mimetypes
import io
from pathlib import Path

from .store import uid


def trace_origins(events):
    """job_id / project_id → (それを始めたツール, 引数)。tool_start の直後の tool_result で結びつける(完成品の「指示」「もう 1 枚」、単発の自動確認に使う)。"""
    decoder = json.JSONDecoder()
    origins, last_start = {}, {}
    for event in events:
        if event.get('kind') == 'tool_start' and isinstance(event.get('args'),dict):
            last_start[event.get('name')] = event['args']
            continue
        if event.get('kind') != 'tool_result':
            continue
        try:
            data,_ = decoder.raw_decode(event.get('text','').lstrip())
        except (ValueError,TypeError):
            continue
        if isinstance(data,dict):
            origin = data.get('project_id') or data.get('job_id')
            args = last_start.get(event.get('name'))
            if origin and args is not None and origin not in origins:
                origins[origin] = (event['name'], args)
    return origins


def origin_text(args):
    text = args.get('prompt') or args.get('direction') or args.get('concept') or args.get('story')
    return text.strip() if isinstance(text,str) and text.strip() else None


class Media:
    def __init__(self, config, store):
        self.config, self.store = config, store
        self.cache = config.data_dir / "previews"
        self.cache.mkdir(exist_ok=True, mode=0o700)
        self.outputs = (config.studio_root / "outputs").resolve()

    def register(self, path, mime=None):
        path = Path(path).resolve()
        report = path.is_relative_to((self.config.data_dir/'reports').resolve()) and path.suffix=='.json'
        if not (path.is_relative_to(self.outputs) or path.is_relative_to(self.cache.resolve()) or report) or not path.is_file():
            return None
        mime = mime or mimetypes.guess_type(str(path))[0]
        if report:
            mime='application/json'
        elif mime=='application/json':
            return None
        if mime not in ("image/jpeg", "image/png", "image/webp", "video/mp4", "video/webm",
                         "audio/mpeg", "audio/wav", "audio/x-wav", "audio/flac", "audio/ogg", "audio/mp4", "application/json"):
            return None
        row = self.store.db.execute("SELECT id FROM assets WHERE path=?", (str(path),)).fetchone()
        id_ = row[0] if row else uid()
        self.store.execute("INSERT OR IGNORE INTO assets VALUES (?,?,?)", (id_, str(path), mime))
        return {"url": f"/media/{id_}", "mime": mime, "name": path.name}

    def resolve(self, id_):
        row = self.store.db.execute("SELECT * FROM assets WHERE id=?", (id_,)).fetchone()
        if not row:
            return None
        # Recheck symlinks and containment on every request.
        return (row["path"], row["mime"]) if self.register(row["path"], row["mime"]) else None

    def image_part(self, asset):
        from PIL import Image, ImageOps
        url = asset.get("url", "")
        if not url.startswith('/media/'):
            raise RuntimeError("画像の登録情報が不正です。")
        resolved = self.resolve(url.removeprefix('/media/'))
        if not resolved or not resolved[1].startswith('image/'):
            raise RuntimeError("添付画像が見つかりません。再度添付してください。")
        try:
            with Image.open(resolved[0]) as source:
                image = ImageOps.exif_transpose(source)
                image.thumbnail((1024,1024))
                rgba = image.convert('RGBA')
                background = Image.new('RGB', rgba.size, 'white')
                background.paste(rgba, mask=rgba.getchannel('A'))
                output = io.BytesIO()
                background.save(output, format='JPEG', quality=85)
        except Exception:
            raise RuntimeError("添付画像を画像認識用に読み込めません。") from None
        return {"type":"image_url", "image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(output.getvalue()).decode()}}

    def finished(self, snapshot):
        """Use only completed job outputs or the assembled project output, never scene strips."""
        outputs = {}

        def collect(data):
            if not isinstance(data,dict) or data.get('status',data.get('state')) != 'completed':
                return
            origin = data.get('project_id') or data.get('job_id')
            if not origin:
                return
            records = [data['output']] if isinstance(data.get('output'),dict) else data.get('outputs',[])
            for index,record in enumerate(records):
                if not isinstance(record,dict) or not isinstance(record.get('file'),str):
                    continue
                path = Path(record['file']).resolve()
                if not path.is_relative_to(self.outputs):
                    continue
                asset = self.register(path)
                if asset:
                    key = f'{origin}:{index}'
                    outputs[key] = {**asset,'media_id':record.get('id'),'origin_id':origin,
                        'title':data.get('title') or record.get('title') or record.get('filename') or path.name,
                        'duration_s':record.get('duration_s'), 'assembled':bool(data.get('project_id'))}

        # Recover finished originals from old history without rerunning an LLM or any generation.
        # Also remember which prompt / direction each job or project came from (the tool_start right before its tool_result), so the
        # finished card can say what it is (2026-12-03: the user mistook the previous output for the result of a new request).
        # origins also keeps the tool and its arguments, so the finished card can offer "one more" with the same settings (server-side only).
        decoder = json.JSONDecoder()
        origins = trace_origins(snapshot.get('events',[]))
        prompts = {origin: origin_text(args) for origin, (_, args) in origins.items() if origin_text(args)}
        for event in snapshot.get('events',[]):
            if event.get('kind') != 'tool_result':
                continue
            try:
                data,_ = decoder.raw_decode(event.get('text','').lstrip())
            except (ValueError,TypeError):
                continue
            collect(data)
        for watch in snapshot.get('watches',[]):
            collect(watch['data'])
        # The latest project/job results appear first; collapse repeated references to one file.
        seen, result = set(), []
        for item in reversed(list(outputs.values())):
            if item['url'] not in seen:
                item['prompt'] = prompts.get(item['origin_id'])
                tool, args = origins.get(item['origin_id'], (None, None))
                # 同じ設定でもう 1 枚 / 1 本(seed だけ変える)が使えるのは、単発の生成だけ(MV・ショートは retry_scene で直す)
                item['again'] = {'generate_image': 'image', 'generate_video': 'video'}.get(tool) if not item['assembled'] else None
                item['_origin'] = (tool, args) if item['again'] else None
                result.append(item)
                seen.add(item['url'])
        return result

    def normalize(self, result):
        texts, assets, objects = [], [], []

        def collect(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if k in ("file", "clip_file") and isinstance(v, str):
                        asset = self.register(v)
                        if asset and asset not in assets:
                            assets.append(asset)
                    else:
                        collect(v)
            elif isinstance(obj, list):
                for v in obj:
                    collect(v)

        for block in result.get("content", []):
            if block.get("type") == "text":
                text = self.config.redact(block.get("text", ""))
                texts.append(text)
                try:
                    obj = json.loads(text)
                    objects.append(obj)
                    collect(obj)
                except ValueError:
                    pass
            elif block.get("type") == "image":
                mime = block.get("mimeType")
                ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(mime)
                encoded = block.get("data", "")
                if ext and len(encoded) <= 12_000_000:
                    try:
                        data = base64.b64decode(encoded, validate=True)
                    except ValueError:
                        continue
                    path = self.cache / (uid() + ext)
                    path.write_bytes(data)
                    assets.append(self.register(path, mime))
        if not texts and result.get("structuredContent"):
            obj = result["structuredContent"]
            texts.append(self.config.redact(json.dumps(obj, ensure_ascii=False)))
            objects.append(obj)
            collect(obj)
        text = "\n".join(texts)[:24000] or "テキスト結果なし"
        if result.get("isError"):
            text = "ツールエラー: " + text
        if assets:
            text += "\n[プレビュー素材を登録しました。画像入力が後続メッセージにある場合だけ視覚的に確認できます。音声と動画の連続映像は直接入力されません。]"
        for asset in assets:
            if asset and asset['mime']=='application/json':
                text += f"\nダウンロード: [{asset['name']}]({asset['url']})"
        return {"text": text, "assets": [a for a in assets if a], "objects": objects,
                "is_error": bool(result.get("isError"))}
