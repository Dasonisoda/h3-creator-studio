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
