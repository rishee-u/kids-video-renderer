import os,json,secrets,tempfile,subprocess,threading,time,shutil
from pathlib import Path
from fastapi import FastAPI,Header,HTTPException,Depends
from fastapi.responses import FileResponse
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
app=FastAPI(); jobs={}; lock=threading.Lock()
def auth(x_api_key:str=Header(default='')):
 key=os.environ.get('RENDER_API_KEY','')
 if not key or not secrets.compare_digest(key,x_api_key):raise HTTPException(401,'Invalid key')
def ff(*args):subprocess.run(['ffmpeg','-nostdin','-y','-loglevel','error',*map(str,args)],check=True,timeout=300)
def work(j,m):
 d=Path(jobs[j]['folder'])
 try:
  jobs[j]['status']='running'
  creds=service_account.Credentials.from_service_account_info(json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']),scopes=['https://www.googleapis.com/auth/drive.readonly'])
  drive=build('drive','v3',credentials=creds,cache_discovery=False)
  def download(id,path):
   with path.open('wb') as f:
    dl=MediaIoBaseDownload(f,drive.files().get_media(fileId=id)); done=False
    while not done: _,done=dl.next_chunk(num_retries=2)
  clips=[]
  for s in sorted(m['scenes'],key=lambda s:s['scene']):
   i=s['scene']; im=d/f'{i}.jpg'; au=d/f'{i}.mp3'; clip=d/f'{i}.mp4'
   download(s['imageDriveId'],im);download(s['audioDriveId'],au)
   ff('-loop','1','-framerate','24','-i',im,'-i',au,'-vf','scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1','-c:v','libx264','-preset','ultrafast','-threads','1','-pix_fmt','yuv420p','-c:a','aac','-ar','44100','-ac','2','-shortest',clip)
   clips.append(f"file '{clip.name}'\n"); im.unlink();au.unlink()
  (d/'clips.txt').write_text(''.join(clips));ff('-f','concat','-safe','0','-i',d/'clips.txt','-c','copy','-movflags','+faststart',d/'final.mp4')
  for s in m['scenes']:(d/f"{s['scene']}.mp4").unlink()
  jobs[j]['status']='completed'
 except Exception as e:
  print(repr(e),flush=True);jobs[j].update(status='failed',error='Rendering failed; inspect server logs');shutil.rmtree(d,ignore_errors=True)
 finally:jobs[j]['finished']=time.time()
@app.get('/')
def home():return {'status':'running'}
@app.post('/jobs',dependencies=[Depends(auth)])
def submit(m:dict):
 scenes=m.get('scenes',[])
 if len(scenes)!=8 or sorted(s.get('scene',0) for s in scenes)!=list(range(1,9)) or any(not s.get('imageDriveId') or not s.get('audioDriveId') for s in scenes):raise HTTPException(400,'Invalid scenes')
 with lock:
  for j,v in list(jobs.items()):
   if time.time()-v.get('finished',time.time())>3600:shutil.rmtree(v['folder'],ignore_errors=True);del jobs[j]
  if any(v['status'] in ('queued','running') for v in jobs.values()):raise HTTPException(429,'Renderer busy')
  j=secrets.token_hex(16);jobs[j]={'status':'queued','folder':tempfile.mkdtemp()};threading.Thread(target=work,args=(j,m),daemon=True).start()
 return {'jobId':j}
@app.get('/jobs/{j}',dependencies=[Depends(auth)])
def status(j:str):
 if j not in jobs:raise HTTPException(404,'Job not found')
 return {k:v for k,v in jobs[j].items() if k in ('status','error')}
@app.get('/jobs/{j}/video',dependencies=[Depends(auth)])
def video(j:str):
 if j not in jobs or jobs[j]['status']!='completed':raise HTTPException(404,'Video unavailable')
 return FileResponse(Path(jobs[j]['folder'])/'final.mp4',media_type='video/mp4',filename='final.mp4')
