/* Image bytes travel over a data channel or the local receiver, never signaling. */
const $=id=>document.getElementById(id), params=new URLSearchParams(location.hash.slice(1));
const receiver=params.has('receiver'), token=params.get('receiver')||params.get('local');
let channel, peer, socket, config, pendingAck, receiveFile, serial=Promise.resolve();
const status=t=>$('status').textContent=t;
const error=e=>status(e.message||String(e));
async function local(path,options={}){const r=await fetch(path,{...options,headers:{'X-Session-Token':token,...options.headers}});const j=await r.json();if(!r.ok)throw Error(j.error||'Request failed');return j;}
function entry(t){const li=document.createElement('li');li.textContent=t;$('results').append(li);return li;}
function connected(){status('Connected to Blender. Choose your images.');$('sender').hidden=false;}
async function upload(file,name){return local('/upload',{method:'POST',headers:{'X-File-Name':encodeURIComponent(name)},body:file});}
async function ackWait(){return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{pendingAck=null;reject(Error('No receipt from Blender. Reconnect and retry.'));},60000);pendingAck=v=>{clearTimeout(timer);pendingAck=null;v.error?reject(Error(v.error)):resolve(v);};});}
function bindChannel(dc){channel=dc;dc.binaryType='arraybuffer';dc.bufferedAmountLowThreshold=65536;dc.onclose=()=>status('Connection closed. Reopen the session in Blender.');dc.onopen=()=>receiver?status('Phone connected. Ready to receive images.'):connected();dc.onmessage=e=>{serial=serial.then(async()=>{
  if(typeof e.data==='string'){const m=JSON.parse(e.data);if(!receiver){if(pendingAck)pendingAck(m);return;}
    if(m.type==='file'){if(receiveFile||!Number.isInteger(m.size)||m.size<1||m.size>33554432||typeof m.name!=='string'||m.name.length>512)throw Error('Invalid image');receiveFile={...m,parts:[],received:0};}
    else if(m.type==='end'){if(!receiveFile||receiveFile.received!==receiveFile.size)throw Error('Incomplete image');const f=receiveFile;receiveFile=null;try{const result=await upload(new Blob(f.parts),f.name);dc.send(JSON.stringify(result));entry(f.name+' — received');}catch(err){dc.send(JSON.stringify({error:err.message}));}}
    else throw Error('Invalid transfer message');
  }else{if(!receiver||!receiveFile||receiveFile.received+e.data.byteLength>receiveFile.size)throw Error('Invalid image data');receiveFile.received+=e.data.byteLength;receiveFile.parts.push(e.data);}
}).catch(e=>{receiveFile=null;error(e);dc.close();});};}
async function remote(service,id,key,role){
  let readyResolve,readyReject;const ready=new Promise((resolve,reject)=>{readyResolve=resolve;readyReject=reject;});const timeout=setTimeout(()=>readyReject(Error('Connection service timed out')),20000);
  const url=new URL('/connect/'+id,service);url.protocol='wss:';url.searchParams.set('role',role);url.searchParams.set('key',key);if(receiver)url.searchParams.set('access',config.pairing_secret);
  socket=new WebSocket(url);socket.onclose=()=>{peer?.close();status('Pairing session ended. Start a new session in Blender.');};socket.onerror=()=>status('Connection service unavailable. Check your internet connection.');
  let candidates=[];let chain=Promise.resolve();
  socket.onmessage=e=>{chain=chain.then(async()=>{const m=JSON.parse(e.data);
    if(m.type==='iceServers'){peer=new RTCPeerConnection({iceServers:m.iceServers});peer.onicecandidate=e=>{if(e.candidate)socket.send(JSON.stringify({type:'candidate',candidate:e.candidate}));};peer.ondatachannel=e=>bindChannel(e.channel);peer.onconnectionstatechange=()=>{if(peer.connectionState==='failed')status('Could not connect. Start a new session and retry.');};clearTimeout(timeout);readyResolve();}
    if(m.type==='ready'&&receiver){bindChannel(peer.createDataChannel('photos'));await peer.setLocalDescription(await peer.createOffer());socket.send(JSON.stringify({type:'description',description:peer.localDescription}));}
    if(m.type==='description'){await peer.setRemoteDescription(m.description);for(const c of candidates)await peer.addIceCandidate(c);candidates=[];if(m.description.type==='offer'){await peer.setLocalDescription(await peer.createAnswer());socket.send(JSON.stringify({type:'description',description:peer.localDescription}));}}
    if(m.type==='candidate'){if(peer.remoteDescription)await peer.addIceCandidate(m.candidate);else candidates.push(m.candidate);}
    if(m.type==='error')throw Error(m.error);
  }).catch(e=>{readyReject(e);error(e);});};
  await ready;
}
$('files').onchange=()=>{$('send').disabled=!$('files').files.length;};
$('send').onclick=async()=>{const files=[...$('files').files];$('send').disabled=true;$('progress').hidden=false;
  try{for(const file of files){if(file.size>33554432)throw Error(file.name+': maximum size is 32 MB');const row=entry(file.name+' — sending');$('progress').max=file.size;$('progress').value=0;
    if(token&&!receiver){await upload(file,file.name);$('progress').value=file.size;}
    else{if(channel?.readyState!=='open')throw Error('Connection is not ready');channel.send(JSON.stringify({type:'file',name:file.name,size:file.size}));
      for(let start=0;start<file.size;start+=16384){while(channel.bufferedAmount>262144){await new Promise(r=>setTimeout(r,25));if(channel.readyState!=='open')throw Error('Connection interrupted');}channel.send(await file.slice(start,start+16384).arrayBuffer());$('progress').value=Math.min(start+16384,file.size);}
      const ack=ackWait();channel.send(JSON.stringify({type:'end'}));await ack;
    }row.textContent=file.name+' — received by Blender';}
    status('Images received. Blender will import them when the receiving project is active.');$('files').value='';
  }catch(e){error(e);}finally{$('send').disabled=!$('files').files.length;}
};
async function start(){
 if(receiver){config=await local('/status');if(config.remote){const id=crypto.randomUUID().replaceAll('-','');const bytes=crypto.getRandomValues(new Uint8Array(32));const key=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');const phone=config.service_url+'/#room='+id+'&key='+key;await local('/pair',{method:'POST',body:JSON.stringify({url:phone})});await remote(config.service_url,id,key,'receiver');config.phone_url=phone;}
   const r=await fetch('/qr.png',{headers:{'X-Session-Token':token}});if(!r.ok)throw Error('Cannot create pairing code');$('qr').src=URL.createObjectURL(await r.blob());$('link').href=config.phone_url;$('pair').hidden=false;status(config.remote?'Scan to connect from your phone.':'Scan while your phone is on the same Wi-Fi.');
 }else if(token){await local('/status');connected();}else if(params.get('room')&&params.get('key')){await remote(location.origin,params.get('room'),params.get('key'),'phone');}else{status('Open Import From Phone in Blender, then scan its QR code.');}
}start().catch(error);
if(receiver)setInterval(async()=>{try{const s=await local('/status');if(s.items.length)status(s.message);}catch(e){peer?.close();socket?.close();error(e);}},2000);
addEventListener('beforeunload',()=>{peer?.close();socket?.close();});
