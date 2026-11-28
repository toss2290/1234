const $=id=>document.getElementById(id),params=new URLSearchParams(location.hash.slice(1));
const host=params.has('receiver'),token=params.get('receiver');
let config,session,socket,peer,channel,epoch='',stopped=false,retryTimer,attempt=0,lastPong=Date.now(),sending=false,receiveFile,ack,serial=Promise.resolve();
let candidates=new Map(),rows=new Map();
let peerRetryTimer,peerWatchdog,offering=false,connectionAttempts=0,connectionBlocked=false;
const MAX_CONNECTION_ATTEMPTS=3;
let maxCount=24;
function setLimit(n){maxCount=n===1?1:24;$('files').multiple=maxCount!==1;if(maxCount===1){$('choose-label').textContent='Choose image';document.querySelector('h1').textContent='Send image to P.Match';}}
let completedBatch=null,closing=false,outgoingBatch=null,lastNotice=0;
const status=t=>{$('status').textContent=t;if(host&&Date.now()-lastNotice>500){lastNotice=Date.now();local('/notice',{method:'POST',body:JSON.stringify({text:t})}).catch(()=>{});}};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const clientKey='device-client-'+(token||params.get('room'));
let client=sessionStorage.getItem(clientKey);if(!client){client=crypto.randomUUID();sessionStorage.setItem(clientKey,client);}
async function local(path,options={}){const r=await fetch(path,{...options,headers:{'X-Session-Token':token,...options.headers},signal:AbortSignal.timeout(45000)});const j=await r.json();if(!r.ok)throw Error(j.error||'Blender is unavailable');return j;}
function signal(m){if(socket?.readyState===1)socket.send(JSON.stringify(m));}
function clearPeer(){clearTimeout(peerRetryTimer);clearTimeout(peerWatchdog);if(ack){ack.reject(Error('Connection interrupted'));ack=null;}receiveFile=null;const old=peer,oldChannel=channel;peer=null;channel=null;if(oldChannel){oldChannel.onclose=null;oldChannel.onopen=null;}if(old){old.onconnectionstatechange=null;old.close();}}
function finish(message){stopped=true;clearTimeout(retryTimer);if(host)signal({type:'end'});clearPeer();socket?.close();status(message);$('send').disabled=true;}
function schedule(){if(stopped||closing)return;clearTimeout(retryTimer);status('Connection interrupted. Reconnecting…');retryTimer=setTimeout(connect,Math.min(1000*2**attempt++,10000));}
async function connectionDiagnostic(current){
 try{
  const stats=await current.getStats(),counts={local:{host:0,srflx:0,relay:0},remote:{host:0,srflx:0,relay:0}};let pairs=0,responses=0;
  for(const item of stats.values()){
   if(item.type==='local-candidate'||item.type==='remote-candidate'){const side=item.type==='local-candidate'?'local':'remote';if(item.candidateType in counts[side])counts[side][item.candidateType]++;}
   if(item.type==='candidate-pair'){pairs++;responses+=item.responsesReceived||0;}
  }
  const fmt=s=>`H${s.host}/S${s.srflx}/R${s.relay}`;
  const received=current._receivedRoutes;
  return `Direct link failed. Local ${fmt(counts.local)}, remote ${fmt(counts.remote)}; pairs ${pairs}, replies ${responses}.`+(received?` Received H${received.host}/S${received.srflx}/M${received.mdns}, added ${received.added}.`:'');
 }catch{return 'Direct link failed. Connection diagnostics unavailable.';}
}
function makePeer(id){clearPeer();epoch=id;peer=new RTCPeerConnection({iceServers:config.iceServers});const current=peer;
 current._epoch=id;current._started=Date.now();
 current._receivedRoutes={host:0,srflx:0,mdns:0,added:0};
 current.onicecandidate=e=>{if(e.candidate&&peer===current)signal({type:'candidate',epoch:id,candidate:e.candidate});};
 current.ondatachannel=e=>{if(peer===current)bind(e.channel);};
 current.onconnectionstatechange=()=>{if(peer!==current||stopped||closing)return;if(['failed','disconnected'].includes(current.connectionState))queuePeerRetry(current);};
 peerWatchdog=setTimeout(()=>{if(peer===current&&channel?.readyState!=='open')queuePeerRetry(current,0);},25000);
 return current;
}
function queuePeerRetry(expected,delay=2000){
 if(peer!==expected||stopped||closing||connectionBlocked)return;clearTimeout(peerRetryTimer);
 peerRetryTimer=setTimeout(()=>{if(peer!==expected||stopped||closing||channel?.readyState==='open')return;restart(expected._epoch);},delay);
}
async function offer(requestEpoch){
 if(stopped||closing||connectionBlocked||offering||!config.iceServers)return;
 if(requestEpoch&&peer&&requestEpoch!==peer._epoch)return;
 // Old phone pages can request a restart without an epoch. Do not let their
 // delayed request destroy a replacement connection that is still negotiating.
 if(peer&&['new','connecting'].includes(peer.connectionState)&&Date.now()-peer._started<25000)return;
 if(connectionAttempts>=MAX_CONNECTION_ATTEMPTS){
  const failed=peer;connectionBlocked=true;clearTimeout(peerRetryTimer);clearTimeout(peerWatchdog);
  if(failed){const detail=await connectionDiagnostic(failed);if(peer===failed)window.transferDiagnostic=detail;}
  if(!stopped&&!closing){status('Could not establish a direct connection. Try another network or start a new device session.');signal({type:'restart',epoch,unavailable:true});}return;
 }
 offering=true;connectionAttempts++;
 try{const p=makePeer(crypto.randomUUID());bind(p.createDataChannel('photos'));const description=await p.createOffer();if(p!==peer)return;await p.setLocalDescription(description);if(p===peer)signal({type:'description',epoch:p._epoch,description:p.localDescription});}
 finally{offering=false;}
}
function restart(expectedEpoch=epoch){if(stopped||closing||connectionBlocked)return;if(expectedEpoch&&peer&&expectedEpoch!==peer._epoch)return;if(socket?.readyState!==1){schedule();return;}status('Direct connection interrupted. Retrying…');if(host)offer(expectedEpoch).catch(e=>status(e.message));else signal({type:'restart',epoch:expectedEpoch});}
function bind(dc){channel=dc;dc.binaryType='arraybuffer';const owner=peer;dc.onopen=()=>{if(dc!==channel||owner!==peer)return;clearTimeout(peerRetryTimer);clearTimeout(peerWatchdog);attempt=0;connectionAttempts=0;connectionBlocked=false;if(host)dc.send(JSON.stringify({type:'limits',max_count:maxCount}));status(host?'Device connected. Ready to receive images.':outgoingBatch?'Images received. Blender will import them when the receiving project is active.':sending?'Resuming image transfer…':'Connected to Blender. Choose images.');$('sender').hidden=host;$('send').disabled=sending||!$('files').files.length;if(!host&&outgoingBatch)dc.send(JSON.stringify({type:'batch',ids:outgoingBatch}));};
 dc.onclose=()=>{if(channel!==dc||peer!==owner)return;if(ack){ack.reject(Error('Connection interrupted'));ack=null;}if(!stopped&&!closing){status('Connection interrupted. Reconnecting…');queuePeerRetry(owner);}};
 dc.onmessage=e=>{serial=serial.then(async()=>{if(dc!==channel)return;
  if(typeof e.data==='string'){
   const m=JSON.parse(e.data);
   if(!host){if(m.type==='limits'){setLimit(m.max_count);return;}if(m.type==='complete'){finish('Images imported.');return;}if(m.type==='receipt'&&ack){m.error?ack.reject(Object.assign(Error(m.error),{permanent:true})):ack.resolve(m);ack=null;}if(m.type==='imports')for(const item of m.items){const row=rows.get(item.id);if(row)row.textContent=row.dataset.name+' — '+(item.status==='error'?item.error:item.status==='imported'?'imported':'received; waiting for Blender');}return;}
   if(m.type==='batch'){if(!Array.isArray(m.ids)||m.ids.length>maxCount||m.ids.some(id=>typeof id!=='string'))throw Error('Invalid batch');completedBatch=m.ids;return;}
   if(m.type==='file'){if(receiveFile||!Number.isInteger(m.size)||m.size<1||m.size>33554432||typeof m.name!=='string'||m.name.length>512)throw Error('Invalid image');receiveFile={...m,parts:[],received:0};}
   else if(m.type==='end'){
    if(!receiveFile||receiveFile.received!==receiveFile.size)throw Error('Incomplete image');const f=receiveFile;receiveFile=null;
    try{const r=await local('/upload',{method:'POST',headers:{'X-File-Name':encodeURIComponent(f.name)},body:new Blob(f.parts)});if(dc.readyState==='open')dc.send(JSON.stringify({type:'receipt',...r}));}
    catch(e){if(dc.readyState==='open')dc.send(JSON.stringify({type:'receipt',error:e.message}));}
   }else throw Error('Invalid message');
  }else{if(!host||!receiveFile||receiveFile.received+e.data.byteLength>receiveFile.size)throw Error('Invalid image data');receiveFile.received+=e.data.byteLength;receiveFile.parts.push(e.data);$('progress').hidden=false;$('progress').max=receiveFile.size;$('progress').value=receiveFile.received;status('Receiving '+receiveFile.name+' — '+Math.round(100*receiveFile.received/receiveFile.size)+'%');}
 }).catch(e=>{status(e.message);dc.close();restart();});};
}
function connect(){
 if(stopped||closing)return;if(Date.now()>session.expires){finish('Session expired. Open a new session in Blender.');return;}
 clearTimeout(retryTimer);const old=socket;if(old){old.onclose=null;old.close();}clearPeer();
 const url=new URL('/v2/connect/'+session.id,config.service_url);url.protocol=url.protocol==='https:'?'wss:':'ws:';url.searchParams.set('role',host?'host':'phone');url.searchParams.set('key',host?session.host:session.phone);url.searchParams.set('client',client);
 const ws=socket=new WebSocket(url);let chain=Promise.resolve();
 ws.onclose=()=>{if(socket===ws&&!stopped&&!closing){clearPeer();schedule();}};
 ws.onerror=()=>status('Connecting to the transfer service…');
 ws.onopen=()=>{lastPong=Date.now();};
 ws.onmessage=e=>{chain=chain.then(async()=>{if(socket!==ws)return;const m=JSON.parse(e.data);lastPong=Date.now();
  if(m.type==='iceServers'){config.iceServers=m.iceServers;session.expires=m.expires;attempt=0;status(host?'Scan the QR code with your device.':'Waiting for the receiving computer…');}
  if(m.type==='ready'&&host){connectionAttempts=0;connectionBlocked=false;clearPeer();await offer();}
  if(m.type==='restart'&&host)await offer(m.epoch);
  if(m.type==='restart'&&!host&&m.unavailable){connectionBlocked=true;clearTimeout(peerRetryTimer);clearTimeout(peerWatchdog);status('Could not establish a direct connection. Try another network or start a new device session.');}
  if(m.type==='description'){
   if(m.description.type==='offer'&&!host){connectionBlocked=false;makePeer(m.epoch);}
   const p=peer;if(!p||p._epoch!==m.epoch)return;await p.setRemoteDescription(m.description);if(p!==peer)return;
   for(const c of candidates.get(m.epoch)||[]){if(p!==peer)return;await addRemoteCandidate(p,c);}candidates.delete(m.epoch);
   if(m.description.type==='offer'){const description=await p.createAnswer();if(p!==peer)return;await p.setLocalDescription(description);if(p===peer)signal({type:'description',epoch:p._epoch,description:p.localDescription});}
  }
  if(m.type==='candidate'){if(peer&&epoch===m.epoch&&peer.remoteDescription)await addRemoteCandidate(peer,m.candidate);else{if(candidates.size>4)candidates.clear();const list=candidates.get(m.epoch)||[];if(list.length<100)list.push(m.candidate);candidates.set(m.epoch,list);}}
 }).catch(e=>{status(e.message);schedule();});};
}
async function addRemoteCandidate(p,c){const route=p._receivedRoutes,s=c.candidate||'';if(route){if(/ typ host(?: |$)/.test(s))route.host++;if(/ typ srflx(?: |$)/.test(s))route.srflx++;if(s.includes('.local'))route.mdns++;}await p.addIceCandidate(c);if(route)route.added++;}
async function waitChannel(){const until=Date.now()+60000;while(channel?.readyState!=='open'){if(connectionBlocked)throw Error('Direct connection unavailable. Try another network or start a new device session.');if(stopped||Date.now()>until)throw Error('Could not reconnect. Keep this page open and tap Send to retry.');await sleep(250);}return channel;}
async function sendFile(file){
 const dc=await waitChannel();dc.send(JSON.stringify({type:'file',name:file.name,size:file.size}));let progressAt=Date.now();
 for(let start=0;start<file.size;start+=16384){
  while(dc.bufferedAmount>262144){if(dc.readyState!=='open'||Date.now()-progressAt>15000){restart();throw Error('Transfer interrupted');}await sleep(25);}
  if(dc!==channel||dc.readyState!=='open')throw Error('Transfer interrupted');dc.send(await file.slice(start,start+16384).arrayBuffer());progressAt=Date.now();$('progress').value=Math.min(file.size,start+16384);
 }
 return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{ack=null;restart();reject(Error('Receipt timed out'));},50000);ack={resolve:r=>{clearTimeout(timer);resolve(r);},reject:e=>{clearTimeout(timer);reject(e);}};dc.send(JSON.stringify({type:'end'}));});
}
$('files').onchange=()=>{$('send').disabled=sending||!$('files').files.length;};
$('send').onclick=async()=>{
 sending=true;outgoingBatch=null;$('send').disabled=true;$('progress').hidden=false;status('Sending images…');
 try{const batch=[];const files=[...$('files').files];if(!files.length||files.length>maxCount)throw Error(maxCount===1?'Choose one image for P.Match.':'Select up to 24 images at a time.');
  for(const file of files){if(file.size<1||file.size>33554432)throw Error(file.name+': maximum size is 32 MB');if(!/\.(jpe?g|png|tiff?)$/i.test(file.name))throw Error('Use JPEG, PNG or TIFF. Export HEIC as JPEG first.');
   const row=document.createElement('li');row.dataset.name=file.name;$('results').append(row);$('progress').max=file.size;let receipt;
   for(let tries=0;tries<3;tries++){try{row.textContent=file.name+' — '+(tries?'retrying':'sending');$('progress').value=0;receipt=await sendFile(file);break;}catch(e){if(e.permanent||tries===2){row.textContent=file.name+' — '+e.message;throw e;}status('Reconnecting; this image will retry automatically…');await sleep(1500);}}
   rows.set(receipt.id,row);batch.push(receipt.id);row.textContent=file.name+' — received; waiting for Blender';
  }outgoingBatch=batch;(await waitChannel()).send(JSON.stringify({type:'batch',ids:batch}));status('Images received. Blender will import them when the receiving project is active.');$('files').value='';
 }catch(e){status(e.message);}finally{sending=false;$('send').disabled=!$('files').files.length;}
};
async function start(){
 if(host){config=await local('/status');setLimit(config.max_count);const storageKey='device-session-'+token;const saved=sessionStorage.getItem(storageKey);session=saved?JSON.parse(saved):null;
  if(!session||Date.now()>session.expires){const r=await fetch(config.service_url+'/v2/session',{method:'POST'});session=await r.json();if(!r.ok)throw Error(session.error||'Cannot open session');sessionStorage.setItem(storageKey,JSON.stringify(session));}
  const url=config.service_url+'/device.html#room='+session.id+'&key='+session.phone+'&expires='+session.expires+'&limit='+maxCount;await local('/pair',{method:'POST',body:JSON.stringify({url})});connect();
  const r=await fetch('/qr.png',{headers:{'X-Session-Token':token}});if(!r.ok)throw Error('Cannot create QR code');$('qr').src=URL.createObjectURL(await r.blob());$('link').href=url;$('pair').hidden=false;
 }else{if(!params.get('room')||!params.get('key'))throw Error('Open Import From Phone/Device in Blender, then scan its QR code.');setLimit(Number(params.get('limit')));config={service_url:location.origin};session={id:params.get('room'),phone:params.get('key'),expires:Number(params.get('expires'))||Date.now()+1800000};connect();}
}
start().catch(e=>status(e.message));
setInterval(()=>{if(stopped||closing)return;if(socket?.readyState===1){if(Date.now()-lastPong>45000){socket.close();schedule();}else signal({type:'ping'});}if(session&&Date.now()>session.expires)finish('Session expired. Open a new session in Blender.');},15000);
if(host)setInterval(async()=>{if(stopped||closing)return;try{const s=await local('/status');if(channel?.readyState==='open'){
 channel.send(JSON.stringify({type:'imports',items:s.items}));
 if(completedBatch?.length&&completedBatch.every(id=>s.items.some(item=>item.id===id&&item.status==='imported'))){
  closing=true;await local('/finish',{method:'POST',body:JSON.stringify({ids:completedBatch})});channel.send(JSON.stringify({type:'complete'}));await sleep(500);finish('Images imported.');
 }
}}catch{finish('Blender session ended.');}},1000);
addEventListener('online',()=>{if(!stopped)connect();});
addEventListener('beforeunload',()=>{stopped=true;clearPeer();socket?.close();});
