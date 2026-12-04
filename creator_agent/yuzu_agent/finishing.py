# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Fixed ffmpeg operations for subtitles/aspect ratio; never accepts shell commands."""
import asyncio
import json
import shutil
from pathlib import Path

from .store import uid


def timestamp(value):
    ms=round(value*1000)
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'


def srt_text(cues):
    rows=[]
    for i,cue in enumerate(cues,1):
        if cue['end']<=cue['start']:
            raise ValueError('字幕の終了は開始より後にしてください。')
        text=cue['text'].replace('\r','').replace('\0','').replace('\n\n','\n')
        rows.append(f'{i}\n{timestamp(cue["start"])} --> {timestamp(cue["end"])}\n{text}\n')
    return '\n'.join(rows)


class Finishing:
    def __init__(self,config,store,production=None):
        self.config,self.store,self.production=config,store,production
        self.tasks={}

    async def start(self,chat,args):
        if not shutil.which('ffmpeg'): raise ValueError('ffmpegが必要です。')
        try:
            source=await self.production.media_file(args['media_id'],'video')
        except ValueError as exc:
            raise ValueError('元動画の'+str(exc)) from None
        if source is None: raise ValueError('仕上げ対象の動画がギャラリーに見つかりません。')
        captions=srt_text(args.get('subtitles',[]))
        duration=record.get('duration_s') or record.get('duration')
        if duration and any(x['end']>float(duration)+0.05 for x in args.get('subtitles',[])):
            raise ValueError('字幕の時刻が動画の長さを超えています。')
        job='local_'+uid()
        data={'job_id':job,'status':'queued','message':'字幕・画角の仕上げを待っています','outputs':[]}
        self.store.execute('INSERT INTO local_exports VALUES (?,?,?)',(job,chat,json.dumps(data,ensure_ascii=False)))
        task=asyncio.create_task(self.run(job,source,args,captions))
        self.tasks[job]=task
        task.add_done_callback(lambda t:self.tasks.pop(job,None))
        return data

    def status(self,id_,chat):
        row=self.store.db.execute('SELECT data FROM local_exports WHERE id=? AND chat=?',(id_,chat)).fetchone()
        if not row: raise ValueError('この会話の書き出しが見つかりません。')
        return json.loads(row[0])

    def save(self,job,data):
        self.store.execute('UPDATE local_exports SET data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),job))

    async def run(self,job,source,args,captions):
        process=None
        directory=self.config.data_dir/'exports'/job
        directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.save(job,{'job_id':job,'status':'running','message':'字幕・画角を仕上げています','outputs':[]})
        try:
            filters=[]
            if args.get('aspect'):
                width,height={'16:9':(1280,720),'9:16':(720,1280),'1:1':(768,768),'4:5':(768,960),'5:4':(960,768)}[args['aspect']]
                if args.get('fit','pad')=='crop':
                    filters.append(f'scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}')
                else:
                    filters.append(f'scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black')
            if captions:
                (directory/'caption.srt').write_text(captions,encoding='utf-8')
                filters.append("subtitles=caption.srt:force_style='FontSize=22,Outline=2,MarginV=24'")
            output=directory/'finished.mp4'
            command=['ffmpeg','-nostdin','-y','-v','error','-i',str(source),'-map','0:v:0','-map','0:a?',
                *(['-vf',','.join(filters)] if filters else []),'-c:v','libx264','-preset','fast','-crf','20','-pix_fmt','yuv420p',
                '-c:a','aac','-b:a','192k','-movflags','+faststart',str(output)]
            process=await asyncio.create_subprocess_exec(*command,cwd=directory,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
            _,error=await asyncio.wait_for(process.communicate(),timeout=900)
            if process.returncode:
                raise RuntimeError('ffmpegで仕上げに失敗しました。字幕フィルター・入力形式を確認してください。')
            try:
                record=await self.production.mcp_json('upload_media',{'path':str(output)})
            except RuntimeError:
                raise RuntimeError('書き出しはできましたがStudioへの登録結果は未確認です。再実行せず状態を確認してください。') from None
            if not record.get('file'): raise RuntimeError('Studioの出力先を確認できません。')
            final=Path(record['file'])
            self.save(job,{'job_id':job,'status':'completed','message':'字幕・画角の仕上げが完了しました',
                'outputs':[{'id':record['id'],'file':str(final),'filename':record.get('filename'),'duration_s':record.get('duration_s')}]})
        except asyncio.CancelledError:
            self.save(job,{'job_id':job,'status':'failed','message':'エージェント終了で仕上げが中断されました。元動画は残っています。','outputs':[]})
            raise
        except Exception as exc:
            self.save(job,{'job_id':job,'status':'failed','message':str(exc) if isinstance(exc,RuntimeError) else f'仕上げ処理エラー ({type(exc).__name__})','outputs':[]})
        finally:
            if process and process.returncode is None:
                process.kill()
                await process.wait()

    async def close(self):
        tasks=list(self.tasks.values())
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
