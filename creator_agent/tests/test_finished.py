# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
from test_agent import config
from yuzu_agent.store import Store
from yuzu_agent.media import Media


def test_final_project_output_excludes_scene_clips_and_contact_sheets(config):
    store=Store(config.data_dir)
    media=Media(config,store)
    media.outputs.mkdir(parents=True)
    final=media.outputs/'mv.mp4'; final.write_bytes(b'video')
    scene=media.outputs/'scene.mp4'; scene.write_bytes(b'scene')
    sheet=media.cache/'sheet.jpg'; sheet.write_bytes(b'sheet')
    data={'project_id':'mv-1','state':'completed','title':'休日の午後','scenes':[{'clip_file':str(scene)}],
        'output':{'id':'final-1','file':str(final)}}
    snapshot={'events':[{'kind':'tool_result','text':json.dumps(data)+'\n[preview note]','assets':[media.register(sheet)]}],
              'watches':[{'data':data}]}
    result=media.finished(snapshot)
    assert len(result)==1 and result[0]['name']=='mv.mp4'
    assert result[0]['assembled'] and result[0]['title']=='休日の午後'
    store.db.close()


def test_only_completed_outputs_not_gallery_or_incomplete_jobs(config):
    store=Store(config.data_dir); media=Media(config,store)
    media.outputs.mkdir(parents=True)
    final=media.outputs/'image.png'; final.write_bytes(b'image')
    record={'id':'image-1','file':str(final)}
    def event(data):return {'kind':'tool_result','text':json.dumps(data)}
    snapshot={'events':[event([record]),event({'job_id':'pending','status':'running','outputs':[record]})]}
    assert not media.finished(snapshot)
    snapshot['events'].append(event({'job_id':'done','status':'completed','outputs':[record]}))
    assert len(media.finished(snapshot))==1
    store.db.close()


def test_finished_path_still_confined_to_studio_outputs(config,tmp_path):
    store=Store(config.data_dir); media=Media(config,store)
    secret=tmp_path/'outside.png'; secret.write_bytes(b'secret')
    data={'job_id':'done','status':'completed','outputs':[{'file':str(secret)}]}
    assert not media.finished({'watches':[{'data':data}]})
    store.db.close()


def test_finished_output_carries_the_prompt_it_came_from(config):
    """完成品の札に「どの指示の結果か」を添える: 直前の tool_start の prompt / direction を job_id・project_id で結びつける。"""
    store=Store(config.data_dir); media=Media(config,store)
    media.outputs.mkdir(parents=True)
    one=media.outputs/'one.png'; one.write_bytes(b'1')
    two=media.outputs/'two.png'; two.write_bytes(b'2')
    def start(name,args):return {'kind':'tool_start','name':name,'args':args}
    def result(name,data):return {'kind':'tool_result','name':name,'text':json.dumps(data)}
    snapshot={'events':[start('generate_image',{'prompt':'a cherry blossom tree','wait':False}),
                        result('generate_image',{'job_id':'job-1','status':'preparing'}),
                        result('進捗監視',{'job_id':'job-1','status':'completed','outputs':[{'id':'m1','file':str(one)}]}),
                        start('generate_image',{'prompt':'a deep valley','wait':False}),
                        result('generate_image',{'job_id':'job-2','status':'completed','outputs':[{'id':'m2','file':str(two)}]})]}
    items=media.finished(snapshot)
    assert [(i['name'],i['prompt']) for i in items]==[('two.png','a deep valley'),('one.png','a cherry blossom tree')]
    store.db.close()


async def test_finished_items_carry_media_id_and_prompt_for_the_page(config):
    """画面のボタン(もう 1 枚・参照に使う)は、完成品の media_id と名前で言葉を組み立てて入力欄に入れるだけ。サーバは実行の口を持たない。"""
    import httpx
    from test_agent import MockMCP, MockLLM
    from yuzu_agent.server import create_app
    mcp, llm = MockMCP(), MockLLM()
    app = create_app(config, mcp, llm)
    async with app.router.lifespan_context(app):
        store, media = app.state.store, Media(config, app.state.store)
        media.outputs.mkdir(parents=True)
        image = media.outputs / 'apple.png'; image.write_bytes(b'png')
        chat = store.new_chat()
        store.event(chat, 'tool_start', {'name': 'generate_image', 'args': {'prompt': 'a red apple', 'wait': False}})
        store.event(chat, 'tool_result', {'name': 'generate_image', 'text': json.dumps(
            {'job_id': 'job-0', 'status': 'completed', 'outputs': [{'id': 'm-apple', 'file': str(image)}]})})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
            h = {"X-Yuzu-Request": "1"}
            item = (await c.get(f"/api/chats/{chat}", headers=h)).json()['finished'][0]
            assert item['media_id'] == 'm-apple' and item['prompt'] == 'a red apple' and 'again' not in item and '_origin' not in item
            for path in (f"/api/chats/{chat}/again", f"/api/chats/{chat}/attachments/from-output", f"/api/chats/{chat}/compare"):
                assert (await c.post(path, headers=h, json={"url": item['url']})).status_code in (404, 405)
