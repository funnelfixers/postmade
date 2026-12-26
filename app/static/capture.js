// One local recording per idea or feedback target. Clear only after a transcript is saved.
const capture = (() => {
  let connection;
  function storage() {
    if (!connection) connection = new Promise((resolve,reject) => {
      const open = indexedDB.open('postmade-voice',1);
      open.onupgradeneeded = () => open.result.createObjectStore('audio');
      open.onsuccess = () => resolve(open.result);
      open.onerror = () => reject(open.error);
    });
    return connection;
  }
  async function audio(key, value) {
    const db = await storage();
    return new Promise((resolve,reject) => {
      const tx = db.transaction('audio','readwrite'), store = tx.objectStore('audio');
      const req = value === undefined ? store.get(key) : value === null ? store.delete(key) : store.put(value,key);
      tx.oncomplete = () => resolve(req.result);
      tx.onabort = () => reject(tx.error);
    });
  }
  function bind(btn, target, hint, options = {}) {
    const main = target.id === 'mkText', key = options.key || (main ? 'idea' : 'feedback:'+OPEN);
    let rec, saved, url, busy=false;
    const panel = document.createElement('div');
    panel.className='capture hidden';
    panel.innerHTML='<p role="status"></p><audio controls></audio><div><button type="button">Retry transcription</button><button type="button">Delete recording</button></div>';
    (hint || target.parentElement).after(panel);
    const [retry, remove] = panel.querySelectorAll('button'), player=panel.querySelector('audio');
    const state = () => ({busy, recording:rec?.state === 'recording', pending:!!saved});
    const changed = () => {
      const current = state();
      if (main) {
        btn.setAttribute('aria-pressed',String(current.recording));
        btn.setAttribute('aria-label',current.recording ? 'Stop recording' : current.busy ? 'Pim is working' : current.pending ? 'Recording available' : 'Speak to Pim');
      }
      options.onState?.(current);
    };
    function lock(value) {
      busy=value;
      btn.disabled=retry.disabled=remove.disabled=value;
      btn.classList.toggle('busy',value);
      if (main) mkState();
      changed();
    }
    function display(blob,message) {
      saved=blob;
      if (url) URL.revokeObjectURL(url);
      if (blob) player.src=url=URL.createObjectURL(blob);
      else player.removeAttribute('src');
      panel.querySelector('p').textContent=message||'';
      panel.classList.toggle('hidden',!blob);
      btn.disabled=!!blob || busy;
      if (main) mkState();
      changed();
    }
    async function send() {
      if (busy || !saved) return;
      lock(true); player.pause(); pim('scan');
      if(hint) hint.textContent='Transcribing…';
      const data=new FormData();
      data.append('audio',saved,saved.type.includes('mp4')?'voice.m4a':'voice.webm');
      try {
        const {text}=await api('/api/transcribe',{method:'POST',body:data});
        if (!text?.trim()) throw new Error('No speech detected.');
        if (!target.isConnected) throw new Error('Reopen your post to recover the recording.');
        target.value=[target.value.trim(),text.trim()].filter(Boolean).join('\n');
        target.dispatchEvent(new Event('input',{bubbles:true})); target.dispatchEvent(new CustomEvent('spoken'));
        if(!main && options.persistText !== false) { try { localStorage.setItem(key,target.value); } catch {} }
        await audio(key,null).catch(()=>{});
        display(null); pim('done');
        if(hint) hint.textContent='Ready. Tap to continue recording';
      } catch(e) {
        display(saved,e.message);
        if(hint) hint.textContent='Your recording is still available';
        pim('error');
      } finally { lock(false); btn.disabled=!!saved; }
    }
    retry.onclick=send;
    remove.onclick=async()=>{
      if (!confirm('Delete this recording from this device?')) return;
      await audio(key,null).catch(()=>{});
      display(null);
      if(hint) hint.textContent=main?'Tap Pim to record your idea':'Tap to record';
    };
    lock(true);
    audio(key).then(blob=>{if(blob)display(blob,'Previous recording recovered on this device.');})
      .catch(()=>{if(hint)hint.textContent='Local storage unavailable. Keep this screen open.';})
      .finally(()=>{lock(false);btn.disabled=!!saved;});
    btn.onclick=async()=>{
      if (busy || saved) return;
      if (rec?.state==='recording') { rec.stop(); return; }
      lock(true);
      let stream;
      try {
        stream=await navigator.mediaDevices.getUserMedia({audio:true});
        const type=['audio/webm','audio/mp4','audio/aac'].find(t=>MediaRecorder.isTypeSupported(t));
        rec=new MediaRecorder(stream,type?{mimeType:type}:{});
        const chunks=[];
        let write=Promise.resolve(), meter=()=>{};
        rec.ondataavailable=e=>{
          if (!e.data.size) return;
          chunks.push(e.data);
          const blob=new Blob(chunks,{type:rec.mimeType});
          write=write.then(()=>audio(key,blob)).catch(()=>toast('Local storage failed. Keep this screen open.'));
        };
        rec.onstop=async()=>{
          lock(true); meter(); stream.getTracks().forEach(t=>t.stop()); btn.classList.remove('on');
          await write;
          saved=chunks.length?new Blob(chunks,{type:rec.mimeType}):null;
          lock(false);
          if(saved) await send();
          else if(hint) hint.textContent='No audio received. Try again.';
        };
        rec.start(3000); meter=listenLevel(stream,btn,hint);
        btn.classList.add('on'); pim('listen'); haptic('light');
      } catch(e) {
        stream?.getTracks().forEach(t=>t.stop()); toast('Could not record. Check your microphone.');
      } finally { lock(false); }
    };
    return {state, dispose() {
      if (busy || rec?.state === 'recording') return false;
      if (url) URL.revokeObjectURL(url);
      player.pause(); panel.remove(); btn.onclick = null;
      return true;
    }};
  }
  return {bind, store: audio};   // store: the same place on this device, for a teleprompter take (prompter.js)
})();
