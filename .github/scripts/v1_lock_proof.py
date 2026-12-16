"""R3 private-source lock proof. Public wrapper, no plaintext artifacts."""
import hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile, urllib.request, hmac
P=pathlib.Path
SDK='ae9b586f34a8443573f82ef57c3bf914a908cbf7'
PRISM='cae9a43572bddb9b20b9350ef7fde3f434a758c7'
PRISM_BLOB='86cdf911709a5806b3c6309e407ae9f44fc8966a'
REFS={'baseline':'ffec41127ea4e73566417a64aaa202d45935b17f','preview':'af1a8c327e5e8ac56409f2b5e441da0866a10c4c'}
INPUTS={"plugins/window/pubspec.yaml":"0da3c78161f50e4739ac35b6d566e8a903a756bc","plugins/proxy/pubspec.yaml":"14e5d4ca4f235f186676420c86e3cef691659e62","plugins/tray/pubspec.yaml":"ff1961bbb9ab305ed64af1b743a791077061035b","plugins/wifi_ssid/pubspec.yaml":"5314d435080def5adaf02edd1087c27c800dfd4e","plugins/code_forge/pubspec.yaml":"085a1c95bd0535ffd211545f9232a999828bf0a3","plugins/dynamic_color/pubspec.yaml":"63372df79f7e9372388253ac520e22aca789b89f","plugins/rust_api/pubspec.yaml":"e609b6874ad82ae4ab30236413e1fb1d10f95b01","plugins/setup/pubspec.yaml":"aa5546ec5271fc55432c3e937a55b40dbb3c6335","plugins/setup/setup_hooks/pubspec.yaml":"129297cb2a44dd4c9b70a8b3e50c413ba0f44793" }
ARM_INPUTS={
    'baseline':{'pubspec.yaml':'c49dbcba549e7302f8892b42d5dc3a775ac209f9','pubspec.lock':'28a60599758aa368b0e5f15b16c394bd8a8ea8e0'},
    'preview':{'pubspec.yaml':'f234ac42bcb4114217179542479a09d1ade21ac6','pubspec.lock':'9922064e4c6d0131af0679f30db9079683362874'}}
VERSIONS={'baseline':b'0.9.5+2026112702','preview':b'0.9.6-v1.preview.1+2026121701'}
CANDIDATE_LOCK_SHA256='1eafb8c7ba3474fb04ca5d501709fbb8f98b2f3f07a304e3c12aa674a007811a'
HEX=re.compile(r'[0-9a-f]{64}\Z')
WHEEL='pyyaml-6.0.3-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl'
WHEEL_SHA='ba1cc08a7ccde2d2ec775841541641e4548226580ab850948cbfda66a1befcdc'
WHEEL_URL='https://files.pythonhosted.org/packages/8b/9d/b3589d3877982d4f2329302ef98a8026e7f4443c765c46cfecc8858c6b4b/'+WHEEL
PRISM_URL='https://github.com/chen08209/prism_ui.git'
STAGES={'lock_setup','lock_sdk','lock_inputs','lock_prism','lock_regen','lock_diff','lock_strict','lock_pin'}
REASONS={'SDK_REVISION','SDK_DART','SDK_LAUNCHER','SDK_JSON','SDK_VERSION','INPUT_PIN','PROOF_MISSING','DIGEST_MISMATCH','CANDIDATE_LOCK_PIN','VERSION_PIN','HTTP','SOLVER','LOCK_GRAPH','ARCHIVE_HASH','RELATIVE_PATH','TOOL_TIMEOUT','COMMAND','AUDIT','WHEEL','UNKNOWN'}
ARMS={'both','baseline','preview'}
SAMPLES=((b'version solving failed','SOLVER'),(b'being a valid resolution','LOCK_GRAPH'),
         (b'lockfile is not an exact match','LOCK_GRAPH'),(b'content hash','ARCHIVE_HASH'),
         (b'could not find package','RELATIVE_PATH'),(b'http error','HTTP'),
         (b'socketexception','HTTP'),(b'failed host lookup','HTTP'))
class Stop(Exception):
    def __init__(self,reason,rc=1): self.reason,self.rc=reason,rc
def gate(ok,reason):
    if not ok: raise Stop(reason)
def sha(raw): return hashlib.sha256(raw).hexdigest()
def blob(raw): return hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()
def isproof(s): return isinstance(s,str) and bool(HEX.fullmatch(s))
def diagnose(txt):
    match={reason for marker,reason in SAMPLES if marker in txt.lower()}
    return next(iter(match)) if len(match)==1 else 'UNKNOWN'
def command(argv,cwd=None,env=None, capture=False,timeout=300):
    argv=[str(a) for a in argv]
    if os.name=='nt' and argv[0]=='flutter':
        # Use the pinned SDK's launcher, not PATH search or repository commands.
        tool=P(os.environ['FLUTTER_ROOT'])/'bin'/'flutter.bat'
        gate(tool.is_file(),'SDK_LAUNCHER')
        gate(not any(x in str(tool) for x in '%!&|<>^"'),'SDK_REVISION')
        argv=[os.environ['COMSPEC'],'/d','/v:off','/c','call',str(tool),*argv[1:]]
    elif argv[0]=='flutter':
        tool=P(os.environ['FLUTTER_ROOT'])/'bin'/'flutter'
        gate(tool.is_file(),'SDK_LAUNCHER')
        argv=[str(tool),*argv[1:]]
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            p=subprocess.run(argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=err,timeout=timeout)
        except subprocess.TimeoutExpired as e: raise Stop('TOOL_TIMEOUT',124) from e
        except OSError as e: raise Stop('COMMAND',126) from e
        n=out.tell()
        if p.returncode:
            out.seek(max(0,n-32768))
            err.seek(max(0,err.tell()-32768))
            raise Stop(diagnose(out.read(32768)+b'\n'+err.read(32768)),p.returncode)
        if capture:
            gate(n<=65536,'COMMAND')
            out.seek(0)
            return out.read(65536)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl): return None
def audit_with_pinned_wheel(work,raw,a,b):
    wheel=work/WHEEL
    try:
        with urllib.request.build_opener(NoRedirect).open(WHEEL_URL,timeout=30) as r:
            gate(r.status==200 and r.geturl()==WHEEL_URL,'WHEEL')
            data=r.read(1_000_001)
        gate(len(data)<1_000_001 and hmac.compare_digest(sha(data),WHEEL_SHA),'WHEEL')
        wheel.write_bytes(data)
    except OSError as e: raise Stop('WHEEL') from e
    sys.path[:0]=[str(wheel),str(P(__file__).resolve().parent)]
    import v1_lock_audit as audit
    import yaml
    gate(yaml.__version__=='6.0.3','WHEEL')
    def official(n,v):
        try: return audit.official_hash(n,v)
        except (OSError,ValueError,audit.AuditError) as e: raise Stop('ARCHIVE_HASH') from e
    try: return audit.audit(raw,a,b,official)
    except (ValueError,audit.AuditError,yaml.YAMLError) as e: raise Stop('AUDIT') from e
def verify_sdk(env):
    # Bootstrap stdout may contain human text on a fresh install. Warm the
    # already-selected SDK, then parse only stdout of the machine invocation.
    command(['flutter','--version'],env=env,timeout=180)
    try: f=json.loads(command(['flutter','--version','--machine'],env=env,capture=True,timeout=180))
    except (ValueError,UnicodeError) as e: raise Stop('SDK_JSON') from e
    gate(isinstance(f,dict),'SDK_JSON')
    gate(f.get('frameworkRevision')==SDK,'SDK_REVISION')
    gate(f.get('frameworkVersion')=='3.50.1','SDK_VERSION')
    gate(f.get('dartSdkVersion')=='3.14.0','SDK_DART')
def pub_env(env,cache):
    new=dict(env)
    for k in ('GITHUB_OUTPUT','GITHUB_ENV','GITHUB_PATH','GITHUB_STEP_SUMMARY'):
        new.pop(k,None)
    new.update(PUB_CACHE=str(cache),PUB_HOSTED_URL='https://pub.dev')
    return new
def execute(mode):
    stage='lock_setup'; arm='both'
    try:
        gate(mode in {'proof','matrix'},'UNKNOWN')
        want=os.environ.get('V1_LOCK_SHA256','')
        if mode=='matrix': gate(isproof(want),'PROOF_MISSING')
        root=P(os.environ['RUNNER_TEMP'])/'v1-sealed'
        env={k:v for k,v in os.environ.items() if not k.startswith('GIT_') and k not in
             {'SOURCE_PAT','GITHUB_TOKEN','GH_TOKEN','SSH_AUTH_SOCK','GIT_ASKPASS',
              'ACTIONS_ID_TOKEN_REQUEST_URL','ACTIONS_ID_TOKEN_REQUEST_TOKEN',
              'PUB_CACHE','PUB_HOSTED_URL','FLUTTER_STORAGE_BASE_URL'}}
        env.update(GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',GIT_TERMINAL_PROMPT='0',
                   RUNNER_DEBUG='0',ACTIONS_STEP_DEBUG='false',ACTIONS_RUNNER_DEBUG='false',
                   CI='true',FLUTTER_SUPPRESS_ANALYTICS='true',DART_SUPPRESS_ANALYTICS='true')
        stage='lock_sdk'; verify_sdk(env)
        with tempfile.TemporaryDirectory(prefix='v1-lock-',dir=root) as td:
            work=P(td)
            stage='lock_prism'; pubdir=work/'public-prism'
            command(['git','init','-q',pubdir],env=env)
            command(['git','-c','credential.helper=','-c','http.followRedirects=false',
                     'fetch','--no-tags','--depth','1',PRISM_URL,PRISM],cwd=pubdir,env=env)
            gate(command(['git','rev-parse','FETCH_HEAD'],cwd=pubdir,env=env,capture=True).decode().strip()==PRISM,'INPUT_PIN')
            prism=command(['git','show','FETCH_HEAD:pubspec.yaml'],cwd=pubdir,env=env,capture=True)
            gate(blob(prism)==PRISM_BLOB,'INPUT_PIN')
            source_lock={}; build_lock={}
            for arm,pin in REFS.items():
                stage='lock_inputs'
                source=root/arm
                gate(command(['git','rev-parse','HEAD'],cwd=source,env=env,capture=True).decode().strip()==pin,'INPUT_PIN')
                gate(command(['git','rev-parse','HEAD:plugins/prism_ui'],cwd=source,env=env,capture=True).decode().strip()==PRISM,'INPUT_PIN')
                dest=work/arm
                for rel,wanted in {**INPUTS,**ARM_INPUTS[arm]}.items():
                    f=source/rel
                    gate(not f.is_symlink() and f.is_file() and f.resolve().is_relative_to(source.resolve()),'INPUT_PIN')
                    raw=f.read_bytes()
                    gate(blob(raw)==wanted,'INPUT_PIN')
                    if rel=='pubspec.yaml':
                        gate(re.findall(rb'(?m)^version:[ \t]*([^\r\n]+)$',raw)==[VERSIONS[arm]],'VERSION_PIN')
                    target=dest/rel; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(raw)
                prism_dest=dest/'plugins/prism_ui/pubspec.yaml'
                prism_dest.parent.mkdir(parents=True); prism_dest.write_bytes(prism)
                source_lock[arm]=(dest/'pubspec.lock').read_bytes()
                if arm=='baseline':
                    stage='lock_regen'
                    command(['flutter','pub','get'],cwd=dest,env=pub_env(env,work/'regen-cache-baseline'),timeout=900)
                    build_lock[arm]=(dest/'pubspec.lock').read_bytes()
                else:
                    # The reviewed candidate already tracks its lock. Never regenerate or write to the candidate source.
                    gate(hmac.compare_digest(sha(source_lock[arm]),CANDIDATE_LOCK_SHA256),'CANDIDATE_LOCK_PIN')
                    build_lock[arm]=source_lock[arm]
            arm='both'; stage='lock_diff'
            gate(build_lock['baseline']==build_lock['preview'],'DIGEST_MISMATCH')
            digest=sha(build_lock['baseline'])
            gate(hmac.compare_digest(digest,CANDIDATE_LOCK_SHA256),'CANDIDATE_LOCK_PIN')
            if mode=='proof': audit_with_pinned_wheel(work,source_lock['baseline'],build_lock['baseline'],source_lock['preview'])
            else: gate(hmac.compare_digest(digest,want),'DIGEST_MISMATCH')
            for arm in REFS:
                stage='lock_strict'
                dest=work/arm
                # Remove resolver-state artifacts; strict proof must reacquire through a separate cache.
                for generated in ('.dart_tool','.flutter-plugins-dependencies','.flutter-plugins'):
                    q=dest/generated
                    if q.is_dir() and not q.is_symlink(): shutil.rmtree(q)
                    else: q.unlink(missing_ok=True)
                command(['flutter','pub','get','--enforce-lockfile'],cwd=dest,
                        env=pub_env(env,work/('strict-cache-'+arm)),timeout=900)
                gate((dest/'pubspec.lock').read_bytes()==build_lock[arm],'DIGEST_MISMATCH')
            arm='both'; stage='lock_pin'
            candidate=root/'preview'/'pubspec.lock'
            gate(not candidate.is_symlink() and candidate.is_file()
                 and candidate.read_bytes()==source_lock['preview'],'CANDIDATE_LOCK_PIN')
            if mode=='proof':
                with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf8') as f: f.write('lock_sha256='+digest+'\n')
                print('V1_LOCK_PROVED arms=2 strict_exit0=2 preserved=196 hosted=12 paths=4')
            else:
                src=root/'baseline'/'pubspec.lock'
                gate(not src.is_symlink() and src.is_file() and src.read_bytes()==source_lock['baseline'],'INPUT_PIN')
                # Build consumers in the matrix still use the existing shared output name.
                # Only baseline needs staging; candidate's originally tracked lock is unchanged.
                fd,tmp_name=tempfile.mkstemp(prefix='.v1-audited-lock-',dir=src.parent)
                try:
                    with os.fdopen(fd,'wb') as f:
                        f.write(build_lock['baseline'])
                    gate(hmac.compare_digest(sha(P(tmp_name).read_bytes()),want),'DIGEST_MISMATCH')
                    os.replace(tmp_name,src)
                finally:
                    P(tmp_name).unlink(missing_ok=True)
                gate(hmac.compare_digest(sha(src.read_bytes()),want) and
                     candidate.read_bytes()==source_lock['preview'],'DIGEST_MISMATCH')
                print('V1_LOCK_MATCHED arms=2 strict_exit0=2')
        return 0
    except Exception as e:
        reason=e.reason if isinstance(e,Stop) and e.reason in REASONS else 'UNKNOWN'
        rc=e.rc if isinstance(e,Stop) and isinstance(e.rc,int) else 1
        print(f'V1_LOCK_FAILED stage={stage if stage in STAGES else "lock_setup"} arm={arm if arm in ARMS else "both"} reason={reason} rc={rc}')
        return 1
if __name__=='__main__':
    # Preserve private files on runners whose default mask is wider.
    os.umask(0o077)
    raise SystemExit(execute(sys.argv[1] if len(sys.argv)==2 else 'invalid'))
