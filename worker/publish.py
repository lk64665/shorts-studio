"""Ephemeral cloud worker. No persistent credentials, media or public artifacts."""
import hashlib
import os
import tempfile
from pathlib import Path
from urllib.parse import quote
import requests
from media import inspect_source, post_caption, speech_preview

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
            p=Path(d);source=p/'source.mp4'
            with requests.get('https://www.googleapis.com/drive/v3/files/'+quote(job['id'],safe=''),
                    params={'alt':'media','supportsAllDrives':'true'},headers={'Authorization':'Bearer '+access()},
                    stream=True,timeout=120) as r:
                r.raise_for_status();size=0
                with source.open('wb') as f:
                    for chunk in r.iter_content(1024*1024):
                        size+=len(chunk)
                        if size>500*1024*1024:raise ValueError('Source exceeds 500 MB processing limit')
                        f.write(chunk)
            info=inspect_source(source)
            with source.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            title=job['title']
            use_caption=config.get('captions',True); override=config.get('hook',''); speech=''
            if use_caption and not override.strip():
                try:speech=speech_preview(source)
                except Exception:print('Speech preview unavailable; using a neutral caption.')
            description=post_caption(title, override, use_caption, speech)
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
            from googleapiclient.http import MediaFileUpload
            youtube=build('youtube','v3',credentials=Credentials(token=access()),cache_discovery=False)
            channels=youtube.channels().list(part='id',mine=True).execute().get('items',[])
            if [x['id'] for x in channels]!=[config['channel_id']]:raise ValueError('YouTube channel changed; reconnect')
            api('update',id=job['id'],state='uploading',sha256=digest,title=title,**info)
            uploading=True
            request=youtube.videos().insert(part='snippet,status',body={
                'snippet':{'title':title,'description':description,'categoryId':'22'},
                'status':{'privacyStatus':config['privacy'],'selfDeclaredMadeForKids':config.get('kids',False),
                          'containsSyntheticMedia':config.get('synthetic',False)}},
                media_body=MediaFileUpload(str(source),mimetype='video/mp4',chunksize=8*1024*1024,resumable=True))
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
