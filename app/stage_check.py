"""One isolated staging check with a synthetic fixture. No customer data."""
import os, subprocess, tempfile, time, json


def check():
    if os.getenv('POSTMADE_STAGE') != '1' or os.getenv('RAILWAY_ENVIRONMENT_NAME') != 'staging':
        return
    with tempfile.TemporaryDirectory() as d:
        os.environ['DATA_DIR']=d
        os.environ['BRAND_JSON']='{"lang":"English"}'
        from . import config, db, jobs, media, main
        from PIL import Image
        def report(name,*data):
            print('QA2', name, *data, flush=True)
        hook='Closed my laptop at *4 pm*.'
        if os.getenv('CHECK_TRANSCRIPTION') == '1':
            try:
                from fastapi import UploadFile
                wav=d+'/speech.wav'
                subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','flite=text=I closed my laptop at four and went for a walk',wav],check=True)
                config.TRANSCRIBE_LANGUAGE='en'
                with open(wav,'rb') as src:
                    transcript=main.transcribe(UploadFile(src,filename='test.wav'))['text']
                report('voice',transcript[:90])
            except Exception as e: report('speech_error',type(e).__name__)
        sample=d+'/sample.mp4'
        subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=540x960:rate=24:duration=4','-pix_fmt','yuv420p',sample],check=True)
        original=sample
        sample=d+'/normalized.mp4'
        media.normalize(original,sample)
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
                        frames=subprocess.check_output(['ffmpeg','-v','error','-i',out['video'],'-vf','scale=54:96,format=gray','-f','rawvideo','-'])
                        import numpy as np
                        diffs=np.abs(np.diff(np.frombuffer(frames,dtype=np.uint8).reshape(-1,54*96).astype(float),axis=0)).mean(axis=1)
                        report('last_frames_motion',float(diffs[-10:].mean()))
            except Exception as e:
                report('render_error',kind,type(e).__name__)
                raise
        report('finished')

if __name__=='__main__': check()
