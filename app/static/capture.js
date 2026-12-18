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
    panel.innerHTML='<p role="status"></p><audio controls></audio><div><button type="button">Opnieuw omzetten</button><button type="button">Verwijder opname</button></div>';
    (hint || target.parentElement).after(panel);
    const [retry, remove] = panel.querySelectorAll('button'), player=panel.querySelector('audio');
    const state = () => ({busy, recording:rec?.state === 'recording', pending:!!saved});
    const changed = () => {
      const current = state();
      if (main) {
        btn.setAttribute('aria-pressed',String(current.recording));
        btn.setAttribute('aria-label',current.recording ? 'Stop de opname' : current.busy ? 'Pim is bezig' : current.pending ? 'Opname beschikbaar' : 'Inspreken met Pim');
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
      if(hint) hint.textContent='Omzetten naar tekst…';
      const data=new FormData();
      data.append('audio',saved,saved.type.includes('mp4')?'voice.m4a':'voice.webm');
      try {
        const {text}=await api('/api/transcribe',{method:'POST',body:data});
        if (!text?.trim()) throw new Error('Geen spraak herkend.');
        if (!target.isConnected) throw new Error('Open je post opnieuw om de opname te herstellen.');
        target.value=[target.value.trim(),text.trim()].filter(Boolean).join('\n');
        target.dispatchEvent(new Event('input',{bubbles:true})); target.dispatchEvent(new CustomEvent('spoken'));
        if(!main && options.persistText !== false) { try { localStorage.setItem(key,target.value); } catch {} }
        await audio(key,null).catch(()=>{});
        display(null); pim('done');
        if(hint) hint.textContent='Klaar. Tik om verder in te spreken';
      } catch(e) {
        display(saved,e.message);
        if(hint) hint.textContent='Je opname is nog beschikbaar';
        pim('error');
      } finally { lock(false); btn.disabled=!!saved; }
    }
    retry.onclick=send;
    remove.onclick=async()=>{
      if (!confirm('Deze opname van dit apparaat verwijderen?')) return;
      await audio(key,null).catch(()=>{});
      display(null);
      if(hint) hint.textContent=main?'Tik op Pim om je idee in te spreken':'Tik om in te spreken';
    };
    lock(true);
    audio(key).then(blob=>{if(blob)display(blob,'Eerdere opname teruggevonden op dit apparaat.');})
      .catch(()=>{if(hint)hint.textContent='Lokale opslag niet beschikbaar. Houd dit scherm open.';})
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
          write=write.then(()=>audio(key,blob)).catch(()=>toast('Lokale opslag mislukt. Houd dit scherm open.'));
        };
        rec.onstop=async()=>{
          lock(true); meter(); stream.getTracks().forEach(t=>t.stop()); btn.classList.remove('on');
          await write;
          saved=chunks.length?new Blob(chunks,{type:rec.mimeType}):null;
          lock(false);
          if(saved) await send();
          else if(hint) hint.textContent='Geen audio ontvangen. Probeer opnieuw.';
        };
        rec.start(3000); meter=listenLevel(stream,btn,hint);
        btn.classList.add('on'); pim('listen'); haptic('light');
      } catch(e) {
        stream?.getTracks().forEach(t=>t.stop()); toast('Opnemen lukt niet. Controleer je microfoon.');
      } finally { lock(false); }
    };
    return {state, dispose() {
      if (busy || rec?.state === 'recording') return false;
      if (url) URL.revokeObjectURL(url);
      player.pause(); panel.remove(); btn.onclick = null;
      return true;
    }};
  }
  return {bind};
})();
