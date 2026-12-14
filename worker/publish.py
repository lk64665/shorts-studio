"""Ephemeral cloud worker. No persistent credentials, media or public artifacts."""
import hashlib
import json
import os
import subprocess
import tempfile
import textwrap
from pathlib import Path
from urllib.parse import quote
import requests

BASE = os.environ['STUDIO_URL'].rstrip('/')

def api(action, **payload):
    # Mint an OIDC identity per request; the app verifies repository ID, owner,
    # main branch, event and exact workflow before granting worker access.
    r = requests.get(os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']+'&audience='+quote(BASE,safe=''),
                     headers={'Authorization':'Bearer '+os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']},timeout=30)
    r.raise_for_status()
    identity=r.json()['value']
    r=requests.post(BASE+'/api/studio?action=worker-'+action,json=payload,
                    headers={'Authorization':'Bearer '+identity},timeout=60)
    r.raise_for_status()
    return r.json()

def access():
    return api('token')['access_token']

def scan(cursor):
    cursor=cursor or {'folders':[],'visited':[],'done':True}
    auth={'Authorization':'Bearer '+access()}
    # Checkpoint each page, so a 10,000+ item folder never needs one huge request.
    for _ in range(20):
        if not cursor['folders']:
            cursor['done']=True
            api('index',rows=[],scan=cursor)
            return
        current=cursor['folders'][0]
        params={'q':f"'{current['id']}' in parents and trashed=false",'pageSize':500,
                'fields':'nextPageToken,files(id,name,mimeType,md5Checksum)',
                'supportsAllDrives':'true','includeItemsFromAllDrives':'true'}
        if current.get('page'):params['pageToken']=current['page']
        r=requests.get('https://www.googleapis.com/drive/v3/files',headers=auth,params=params,timeout=60)
        r.raise_for_status();data=r.json();rows=[]
        for f in data.get('files',[]):
            if f['mimeType']=='application/vnd.google-apps.folder':
                if f['id'] not in cursor['visited'] and not any(x['id']==f['id'] for x in cursor['folders']):
                    cursor['folders'].append({'id':f['id'],'page':None})
            elif f['mimeType'].startswith('video/'):
                rows.append({'id':f['id'],'name':f['name'],'md5':f.get('md5Checksum')})
        if data.get('nextPageToken'):current['page']=data['nextPageToken']
        else:
            cursor['visited'].append(current['id']);cursor['folders'].pop(0)
        cursor['done']=not cursor['folders']
        api('index',rows=rows,scan=cursor)

def run(args,cwd=None):
    result=subprocess.run(args,cwd=cwd,capture_output=True,text=True,timeout=1200)
    if result.returncode:raise ValueError('Media processing failed')
    return result.stdout

def probe(path):
    data=json.loads(run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)]))
    v=next((s for s in data['streams'] if s['codec_type']=='video'),None)
    if not v:raise ValueError('No video track')
    return {'duration':float(data['format'].get('duration',0)),
            'has_audio':any(s['codec_type']=='audio' for s in data['streams']),
            'width':v['width'],'height':v['height']}

def stamp(t):
    n=max(0,round(t*1000));return f'{n//3600000:02}:{n//60000%60:02}:{n//1000%60:02},{n%1000:03}'

def render(source,out,hook,captioned):
    p=source.parent
    filters=['scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2',
             'pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black','setsar=1']
    if hook:
        text=hook.replace('<','').replace('>','').replace('\n',' ')
        (p/'hook.srt').write_text('1\n00:00:00,000 --> 00:00:04,000\n'+'\n'.join(textwrap.wrap(text,32))+'\n')
        filters.append("subtitles=hook.srt:force_style='FontName=DejaVu Sans,FontSize=18,Alignment=8,MarginV=35,Outline=2'")
    if captioned:
        from faster_whisper import WhisperModel
        model=WhisperModel('base',device='cpu',compute_type='int8')
        segments,_=model.transcribe(str(source),task='translate',vad_filter=True)
        blocks=[]
        for s in segments:
            text=s.text.strip().replace('<','').replace('>','').replace('-->','→')
            if text:blocks.append(f'{len(blocks)+1}\n{stamp(s.start)} --> {stamp(s.end)}\n'+'\n'.join(textwrap.wrap(text,34))+'\n')
        if blocks:
            (p/'captions.srt').write_text('\n'.join(blocks),encoding='utf-8')
            filters.append("subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=16,Alignment=2,MarginV=55,Outline=2'")
    run(['ffmpeg','-y','-v','error','-i',str(source),'-map','0:v:0','-map','0:a:0',
         '-vf',','.join(filters),'-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p',
         '-c:a','aac','-b:a','192k','-movflags','+faststart',str(out)],cwd=p)
    before,after=probe(source),probe(out)
    if not after['has_audio'] or abs(before['duration']-after['duration'])>1:raise ValueError('Output validation failed')

def publish():
    state=api('start');config=state['config']
    if not state['connected']:
        print('Waiting for Google connection. No media processed.');return
    if not state.get('scan',{}).get('done'):scan(state.get('scan'))
    if not config['enabled']:
        print('Uploader paused. Index checkpoint saved.');return
    job=api('claim')['job']
    if not job:
        print('No eligible upload: queue empty, daily cap reached, or an unresolved job exists.');return
    uploading=False
    try:
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);source=p/'source.mp4';out=p/'output.mp4'
            with requests.get('https://www.googleapis.com/drive/v3/files/'+quote(job['id'],safe=''),
                    params={'alt':'media','supportsAllDrives':'true'},headers={'Authorization':'Bearer '+access()},
                    stream=True,timeout=120) as r:
                r.raise_for_status();size=0
                with source.open('wb') as f:
                    for chunk in r.iter_content(1024*1024):
                        size+=len(chunk)
                        if size>500*1024*1024:raise ValueError('Source exceeds 500 MB processing limit')
                        f.write(chunk)
            info=probe(source)
            if not 0<info['duration']<=180:raise ValueError('Source must be 180 seconds or shorter')
            if not info['has_audio']:raise ValueError('Source has no audio')
            import re
            volume=subprocess.run(['ffmpeg','-v','info','-i',str(source),'-vn','-af','volumedetect','-f','null','-'],capture_output=True,text=True,timeout=180)
            match=re.search(r'mean_volume: ([\-\w.]+) dB',volume.stderr)
            if volume.returncode or not match:raise ValueError('Audio level check failed')
            if float(match.group(1)) < -55:raise ValueError('Source audio is silent or extremely quiet')
            with source.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            title=job['title']
            render(source,out,config.get('hook') or title,config.get('captions',True))
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
            from googleapiclient.http import MediaFileUpload
            youtube=build('youtube','v3',credentials=Credentials(token=access()),cache_discovery=False)
            channels=youtube.channels().list(part='id',mine=True).execute().get('items',[])
            if [x['id'] for x in channels]!=[config['channel_id']]:raise ValueError('YouTube channel changed; reconnect')
            api('update',id=job['id'],state='uploading',sha256=digest,title=title,**info)
            uploading=True
            request=youtube.videos().insert(part='snippet,status',body={
                'snippet':{'title':title,'description':'#Shorts','categoryId':'22'},
                'status':{'privacyStatus':config['privacy'],'selfDeclaredMadeForKids':config.get('kids',False),
                          'containsSyntheticMedia':config.get('synthetic',False)}},
                media_body=MediaFileUpload(str(out),mimetype='video/mp4',chunksize=8*1024*1024,resumable=True))
            response=None
            while response is None:_,response=request.next_chunk(num_retries=3)
            api('update',id=job['id'],state='uploaded',youtube_id=response['id'])
            print('Upload completed and recorded. Media removed from runner.')
    except Exception as e:
        # Never put filenames, access tokens, source URLs or Google response bodies in public logs.
        reason=str(e) if isinstance(e,ValueError) else 'Provider or processing error; review the connection and quota.'
        try:api('update',id=job['id'],state='uncertain' if uploading else 'held',error=reason)
        except Exception:pass
        print('Job held for review. No automatic re-upload will occur.')

if __name__=='__main__':
    try:publish()
    except Exception:
        print('Worker could not complete its check. Review the dashboard connection and provider status.')
        raise SystemExit(1)
