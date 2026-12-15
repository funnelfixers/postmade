"""One isolated staging check with a synthetic fixture. No customer data."""
import os, subprocess, tempfile, time, json
from pathlib import Path

def check():
    if os.getenv('POSTMADE_STAGE') != '1' or os.getenv('RAILWAY_ENVIRONMENT_NAME') != 'staging':
        return
    with tempfile.TemporaryDirectory() as d:
        os.environ['DATA_DIR']=d
        os.environ['BRAND_JSON']='{"lang":"English"}'
        from . import config, planner, studio, db, jobs
        import httpx
        from PIL import Image
        def report(name,*data):
            print('QA1', name, *data, flush=True)
        for label,url,auth in [
            ('transcribe_model','https://api.openai.com/v1/models/'+config.TRANSCRIBE_MODEL,{'Authorization':'Bearer '+config.OPENAI_API_KEY}),
            ('apify','https://api.apify.com/v2/users/me',{'Authorization':'Bearer '+config.APIFY_TOKEN}),
            ('writer','https://api.anthropic.com/v1/models/'+config.WRITER_MODEL,{'x-api-key':config.ANTHROPIC_API_KEY,'anthropic-version':'2023-06-01'})]:
            try: report(label,httpx.get(url,headers=auth,timeout=12).status_code)
            except Exception as e: report(label,type(e).__name__)
        hook='A walk after work'
        try:
            studio.local.item='qa'
            c=planner.concept({'lang':'English'},'Test case. Ik heb vandaag om vier uur mijn laptop dichtgeklapt en ben tien minuten zonder telefoon gaan wandelen. Schrijf in het Engels.')
            hook=c['hook']
            report('concept',c.get('format'),bool(c.get('caption')),str(hook)[:120],studio.costs('qa'))
        except Exception as e: report('concept_error',type(e).__name__,str(e).split(':')[0][:35])
        sample=d+'/sample.mp4'
        subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=540x960:rate=24:duration=4','-pix_fmt','yuv420p',sample],check=True)
        db.put('library','sample',dict(status='ready',kind='video',file=sample,dur=4,w=540,h=960))
        for kind,plan in [
            ('carousel',{'slides':[{'clip_id':'sample','t':i,'lines':[t]} for i,t in enumerate([hook,'Ten minutes *outside*'])]}),
            ('reel',{'dur':3,'shots':[{'clip_id':'sample','start':0,'t0':0,'t1':3}],'blocks':[{'t0':0,'t1':3,'lines':[hook]}]})]:
            try:
                db.put('items',kind,dict(plan=plan,kind=kind,status='queued',request={},edited=True))
                for n in range(2 if kind=='reel' else 1):
                    t=time.monotonic()
                    if n:
                        plan['blocks'][0]['lines']=['Ten minutes *outside*']
                        db.update('items',kind,plan=plan)
                    jobs.do_render(kind)
                    item=db.get('items',kind)
                    report(kind,n,item['status'],round(time.monotonic()-t,2))
                    out=item['outputs']
                    if kind=='carousel': report('slides',[Image.open(f).size for f in out['slides']])
                    else:
                        v=subprocess.check_output(['ffprobe','-v','error','-select_streams','v','-show_entries','stream=width,height,nb_frames,duration','-of','json',out['video']])
                        report('video',json.loads(v)['streams'],os.stat(out['clean']).st_nlink)
            except Exception as e: report('render_error',kind,type(e).__name__)
        report('finished')

if __name__=='__main__': check()
