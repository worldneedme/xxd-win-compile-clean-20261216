"""Host side of legacy/pipe.rs. Same request envelopes as record_test.go."""
import win32pipe as pipe, win32file as io, win32api
import subprocess as sp, json, secrets, time, tempfile, threading, socket
from pathlib import Path
import requests, yaml

class Host:
    def __init__(self,exe):
        name=r'\\.\pipe\FlClashCore_'+secrets.token_hex(12)
        self.h=pipe.CreateNamedPipe(name,pipe.PIPE_ACCESS_DUPLEX|0x80000,
            pipe.PIPE_TYPE_BYTE|pipe.PIPE_WAIT|8,1,65536,65536,0,None)
        self.proc=sp.Popen([str(exe),name],cwd=exe.parent,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        self.owner=win32api.GetCurrentThreadId()
        self.seq=0
        self.stage='connect'
        self.guard(15,lambda:pipe.ConnectNamedPipe(self.h,None))
        import ctypes
        pid=ctypes.c_ulong()
        if not ctypes.windll.kernel32.GetNamedPipeClientProcessId(ctypes.c_void_p(int(self.h)),ctypes.byref(pid)) or pid.value!=self.proc.pid:
            raise RuntimeError('identity')
    def guard(self,seconds,fn):
        import ctypes
        k=ctypes.windll.kernel32
        k.OpenThread.restype=ctypes.c_void_p
        th=ctypes.c_void_p(k.OpenThread(1,False,self.owner))
        t=threading.Timer(seconds,lambda:k.CancelSynchronousIo(th))
        t.start()
        try: return fn()
        finally:
            t.cancel()
            t.join()
            k.CloseHandle(th)
    def read(self,n):
        b=bytearray()
        while len(b)<n:
            chunk=io.ReadFile(self.h,min(65536,n-len(b)))[1]
            if not chunk: raise EOFError()
            b.extend(chunk)
        return bytes(b)
    def call(self,method,args=None):
        self.stage=method
        self.seq+=1
        key=str(self.seq)
        body=json.dumps(dict(id=key,method=method,arguments=args)).encode()
        def exchange():
            io.WriteFile(self.h,len(body).to_bytes(4,'little')+body)
            while True:
                n=int.from_bytes(self.read(4),'little')
                if not 0<n<=67108864: raise ValueError()
                msg=json.loads(self.read(n))
                if msg.get('id')==key:
                    if msg.get('error'): raise RuntimeError('rpc_error')
                    return msg['result']
        return self.guard(30,exchange)
    def close(self):
        io.CloseHandle(self.h)
        try: self.proc.wait(4)
        except sp.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()

def exercise(exe,kernel,nodes,log):
    import ctypes
    rows=[]
    endpoint="https://cp.cloudflare.com/generate_204"
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)/'blank.yaml'
        base.write_text('{}')
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            port=s.getsockname()[1]
        group="Acceptance"
        names=[n['name'] for n in nodes]
        cfg={'mixed-port':port,'allow-lan':False,'mode':'rule','proxies':nodes,
             'proxy-groups':[{'name':group,'type':'select','proxies':names}],
             'rules':['MATCH,'+group]}
        h=Host(exe)
        try:
            h.call('core.init',{'home-dir':tmp,'version':0})
            h.call('config.setup',{'base':{'path':str(base),'overlay':json.dumps(cfg,ensure_ascii=False)},'selected-map':{group:names[0]},'options':{}})
            listings=h.call('proxy.list')['proxies']
            if not all(n in listings for n in names+[group]): raise ValueError()
            h.call('listener.start')
            log(kernel+'_ready',True)
            seen=set()
            for i,node in enumerate(nodes,1):
                protocol=node['type'].lower()
                if protocol in seen and protocol not in ('anytls','trojan','juicity'): continue
                seen.add(protocol)
                if protocol not in 'nowhere juicity trusttunnel mieru naive naiveproxy anytls trojan vless hysteria2 ss vmess hy2'.split():
                    protocol='unknown'
                name=node['name']
                for n in range(1,4):
                    row=dict(node_index=i,protocol=protocol,kernel=kernel,round=n)
                    rows.append(row)
                    try:
                        h.call('proxy.select',{'group-name':group,'proxy-name':name})
                        current=h.call('proxy.list')['proxies'][group]
                        if current.get('now',current.get('selected'))!=name:
                            row['error']='selection'
                            continue
                        resp=h.call('proxy.testDelay',{'proxy-name':name,'test-url':endpoint,'timeout':8000})
                        value=resp.get('value')
                        row['delay']=value if type(value) is int else 'no_delay'
                        t=time.monotonic()
                        with requests.Session() as client:
                            client.trust_env=False
                            res=client.get(endpoint,proxies={'https':'http://127.0.0.1:'+str(port)},allow_redirects=False,timeout=10)
                            row['http']=res.status_code
                            if res.status_code==204: row['ms']=round(1000*(time.monotonic()-t))
                    except requests.RequestException as e: row['error']=type(e).__name__
                    except Exception: row['error']=h.stage
        finally:
            log(kernel+'_stage',h.stage)
            h.close()
            log(kernel+'_matrix',rows)
    return rows
