"""Temporary image receiver. This module never calls Blender APIs."""
import hashlib, io, json, queue, secrets, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote

MAX_FILE=32*1024*1024
MAX_TOTAL=512*1024*1024
MAX_COUNT=24

def prepare_image(data, name, folder):
    from PIL import Image, ImageOps
    suffix=Path(name).suffix.lower()
    if suffix not in {'.jpg','.jpeg','.png','.tif','.tiff'}:
        raise ValueError('Use JPEG, PNG or TIFF. Export HEIC images as JPEG first.')
    with Image.open(io.BytesIO(data)) as im:
        if im.format not in {'JPEG','PNG','TIFF'}:raise ValueError('Unsupported image content.')
        w,h=im.size
        if min(w,h)<64 or w*h>100_000_000:raise ValueError('Use images from 64 pixels per side to 100 megapixels.')
        im.verify()
    digest=hashlib.sha256(data).hexdigest()
    clean=''.join(c if c.isalnum() or c in '._- ' else '_' for c in Path(name.replace('\\','/')).name)[:90]
    original=folder/(digest[:12]+'_'+clean)
    original.write_bytes(data)
    with Image.open(io.BytesIO(data)) as im:
        if im.getexif().get(274,1)!=1:
            normalized=ImageOps.exif_transpose(im)
            if normalized.mode not in {'RGB','RGBA','L','LA','I','I;16'}:normalized=normalized.convert('RGB')
            path=folder/(digest[:12]+'_'+Path(clean).stem+'_upright.png')
            normalized.save(path,exif=normalized.getexif().tobytes())
            return path,digest
    return original,digest

class Session:
    def __init__(self,folder,assets,remote=False,target_mode="RECONSTRUCTION"):
        self.target_mode=target_mode;self.max_count=MAX_COUNT
        self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True)
        self.assets=Path(assets);self.remote=remote
        self.token=secrets.token_urlsafe(32);self.queue=queue.Queue();self.receipts={}
        self.upload_lock=threading.Lock();self.pairing_secret="";self.lock=threading.Lock();self.activity=time.monotonic();self.total=0;self.closed=False
        self.message='Waiting for images';self.phone_url='';self.service_url=''
        self.finish_at=None
        ip='127.0.0.1'
        if not remote:
            try:
                with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                    sock.connect(('8.8.8.8',80));ip=sock.getsockname()[0]
            except OSError:
                ip=socket.gethostbyname(socket.gethostname())
        self.server=ThreadingHTTPServer(('127.0.0.1' if remote else '0.0.0.0',0),self.handler())
        self.server.daemon_threads=True
        self.port=self.server.server_port;self.ip=ip
        self.local_url=f'http://{ip}:{self.port}/'
        self.desktop_url=f'http://127.0.0.1:{self.port}/#receiver={self.token}'
        self.allowed_hosts={f'127.0.0.1:{self.port}',f'localhost:{self.port}',f'{ip}:{self.port}'}
        if not remote:self.phone_url=self.local_url+'#local='+self.token
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def close(self):
        if self.closed:return
        self.closed=True
        threading.Thread(target=lambda:(self.server.shutdown(),self.server.server_close()),daemon=True).start()

    def handler(self):
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,code,body,kind='application/json'):
                if not isinstance(body,bytes):body=json.dumps(body).encode()
                self.send_response(code);self.send_header('Content-Type',kind)
                self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store')
                self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
                self.end_headers();self.wfile.write(body)
            def valid(self):
                if owner.closed or time.monotonic()-owner.activity>1800:return False
                if self.headers.get('Host') not in owner.allowed_hosts:return False
                origin=self.headers.get('Origin')
                if origin and origin not in {'http://'+h for h in owner.allowed_hosts}:return False
                return secrets.compare_digest(self.headers.get('X-Session-Token',''),owner.token)
            def do_GET(self):
                path=urlsplit(self.path).path
                if self.headers.get('Host') not in owner.allowed_hosts:return self.reply(403,{'error':'Invalid host'})
                if path in {'/','/device.js','/style.css'}:
                    file=owner.assets/({'/':'device.html'}.get(path,path[1:]))
                    kind={'/':'text/html; charset=utf-8','/device.js':'text/javascript','/style.css':'text/css'}[path]
                    return self.reply(200,file.read_bytes(),kind)
                if not self.valid():return self.reply(403,{'error':'Session expired or not paired'})
                if path=='/status':
                    with owner.lock:items=list(owner.receipts.values())
                    return self.reply(200,dict(message=owner.message,items=items,phone_url=owner.phone_url,service_url=owner.service_url,remote=owner.remote,max_count=owner.max_count))
                if path=='/qr.png':
                    if not owner.phone_url:return self.reply(409,{'error':'Connecting'})
                    import segno
                    out=io.BytesIO();segno.make(owner.phone_url,micro=False).save(out,kind='png',scale=6)
                    return self.reply(200,out.getvalue(),'image/png')
                return self.reply(404,{'error':'Not found'})
            def do_POST(self):
                with owner.upload_lock:self.post_serial()
            def post_serial(self):
                if not self.valid():return self.reply(403,{'error':'Session expired or not paired'})
                path=urlsplit(self.path).path
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=MAX_FILE:return self.reply(413,{'error':'Maximum file size is 32 MB'})
                    self.connection.settimeout(30)
                    if path=='/notice':
                        if size>4096:raise ValueError('Invalid status')
                        data=json.loads(self.rfile.read(size))
                        if owner.finish_at is None:owner.message=str(data.get('text',''))[:160]
                        return self.reply(200,{'ok':True})
                    if path=='/finish':
                        if size>4096:raise ValueError('Invalid completion data')
                        data=json.loads(self.rfile.read(size));ids=data.get('ids',[])
                        if not ids or any(owner.receipts.get(i,{}).get('status')!='imported' for i in ids):raise ValueError('Images are still waiting for import')
                        owner.finish_at=time.monotonic()+4;owner.message='Images imported.'
                        return self.reply(200,{'ok':True})
                    if path=='/pair':
                        if size>4096:raise ValueError('Invalid pairing data')
                        data=json.loads(self.rfile.read(size));url=data['url']
                        if not owner.remote or not url.startswith(owner.service_url.rstrip('/')+'/device.html#'):raise ValueError('Invalid pairing address')
                        owner.phone_url=url;owner.message='Scan the QR code on your phone'
                        return self.reply(200,{'ok':True})
                    if path!='/upload':return self.reply(404,{'error':'Not found'})
                    with owner.lock:
                        if owner.total+size>MAX_TOTAL:
                            return self.reply(413,{'error':'Session limit reached. Start another session.'})
                        owner.total+=size
                    data=self.rfile.read(size)
                    if len(data)!=size:raise ValueError('Transfer interrupted; retry this file')
                    name=unquote(self.headers.get('X-File-Name','image.jpg'))
                    digest=hashlib.sha256(data).hexdigest()
                    with owner.lock:
                        if digest in owner.receipts:return self.reply(200,owner.receipts[digest])
                    if len(owner.receipts)>=owner.max_count:return self.reply(413,{'error':'P.Match accepts one image per session.' if owner.max_count==1 else 'Session image limit reached.'})
                    file,digest=prepare_image(data,name,owner.folder)
                    receipt=dict(id=digest,name=Path(file).name,status='queued')
                    with owner.lock:owner.receipts[digest]=receipt
                    owner.queue.put((file,digest));owner.activity=time.monotonic()
                    owner.message='Image received; waiting for Blender import'
                    return self.reply(200,receipt)
                except Exception as exc:return self.reply(400,{'error':str(exc)})
        return Handler
