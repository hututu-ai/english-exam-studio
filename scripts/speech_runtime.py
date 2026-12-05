#!/usr/bin/env python3
"""Unified speech environment probe/preparation for Windows and macOS (CPU default).

Supports lightweight faster-whisper (no PyTorch, ~80MB, native word timestamps) as the
recommended fast path for teacher laptops, while continuing to reuse any existing
WhisperX environment without forcing a reinstall. Supports optional China mirrors
(--mirror cn or EXAM_CHINA_MIRROR=1 / HF_ENDPOINT / PIP_INDEX_URL).
"""
import argparse,json,os,shutil,sys,time
from pathlib import Path
from bounded_command import run
from platform_tools import runtime_root
VERSION='3.8.6'
CN_PIP_MIRROR='https://pypi.tuna.tsinghua.edu.cn/simple'
CN_HF_ENDPOINT='https://hf-mirror.com'

PROBE_SNIPPET=(
    "import json,importlib.metadata;"
    "out=None\n"
    "try:\n"
    " import whisperx,torch,nltk\n"
    " out={'engine':'whisperx','version':importlib.metadata.version('whisperx'),'torch':torch.__version__}\n"
    "except Exception:\n"
    " try:\n"
    "  import faster_whisper\n"
    "  out={'engine':'faster_whisper','version':importlib.metadata.version('faster-whisper')}\n"
    " except Exception as e:\n"
    "  raise SystemExit(str(e))\n"
    "print(json.dumps(out))"
)

def python_in(root):return Path(root)/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
def candidates(explicit=None):
    values=[explicit,os.environ.get('EXAM_WHISPERX_PYTHON'),os.environ.get('EXAM_SPEECH_PYTHON'),
            str(python_in(runtime_root()/'speech-env')),str(python_in(runtime_root()/'whisperx-env')),sys.executable]
    return list(dict.fromkeys(str(Path(x).absolute()) for x in values if x and Path(x).is_file()))

def probe(python=None):
    attempts=[]
    for exe in candidates(python):
        code,out,err=run([exe,'-c',PROBE_SNIPPET],40)
        if code==0:
            try:
                data=json.loads(out.strip().splitlines()[-1])
                data.setdefault('engine','whisperx')
                return {'status':'package_ready','python':exe,**data,'models':'not_probed','next_step':'short_audio_smoke_test','attempts':attempts}
            except (ValueError,IndexError):pass
        attempts.append({'python':exe,'exit_code':code,'error':'环境检查未通过：'+(err.strip().splitlines()[-1] if err.strip() else '未返回有效版本信息')})
    return {'status':'needs_setup','python':None,'attempts':attempts,'next_step':'speech_runtime.py prepare（安装前需说明并授权；国内网络推荐加 --mirror cn）'}

def mirror_config(mirror=None):
    raw=(mirror or '').strip()
    if not raw and os.environ.get('EXAM_CHINA_MIRROR','').strip().lower() in ('1','true','yes','cn'):
        raw='cn'
    if raw.lower()=='cn':
        return {'pip_index':os.environ.get('PIP_INDEX_URL') or CN_PIP_MIRROR,'hf_endpoint':os.environ.get('HF_ENDPOINT') or CN_HF_ENDPOINT}
    if raw.startswith(('http://','https://')):
        return {'pip_index':raw,'hf_endpoint':os.environ.get('HF_ENDPOINT') or ''}
    return {'pip_index':os.environ.get('PIP_INDEX_URL') or '','hf_endpoint':os.environ.get('HF_ENDPOINT') or ''}

def prepare(root,base_python=None,approved=False,seconds=180,cache=None,engine='faster_whisper',mirror=None):
    if engine not in ('faster_whisper','whisperx'):
        raise ValueError(f'不支持的语音引擎：{engine}（可选 faster_whisper 或 whisperx）')
    root=Path(root).resolve();python=python_in(root);existing=probe(str(python) if python.exists() else base_python)
    if existing['status']=='package_ready' and not approved:return existing
    if not approved:
        if engine=='faster_whisper':
            changes='创建独立虚拟环境并安装轻量 faster-whisper 与内置 imageio-ffmpeg（免 PyTorch、免手工装 FFmpeg，原生逐词时间戳，不修改系统 Python）；国内网络可加 --mirror cn 使用国内镜像'
            space='依赖与内置 FFmpeg 共约 110–180 MB，首次转写另需约 150 MB 英文模型缓存'
        else:
            changes='创建独立虚拟环境并安装 WhisperX CPU 依赖与内置 imageio-ffmpeg；不修改系统 Python；模型在短音频验证时按需下载'
            space='依赖和模型需要数GB，取决于已有缓存'
        return {'status':'awaiting_install_approval','engine':engine,'directory':str(root),'changes':changes,'space':space,'next_step':'获得安装授权后加 --install-approved'}
    base=base_python or sys.executable
    if existing['status']=='package_ready':
        python=Path(existing['python']);engine=existing.get('engine',engine)
    cfg=mirror_config(mirror)
    pip_extra=['-i',cfg['pip_index']] if cfg['pip_index'] else []
    deadline=time.monotonic()+seconds;root.parent.mkdir(parents=True,exist_ok=True)
    commands=[]
    if existing['status']!='package_ready' and not python.exists():commands.append([base,'-m','venv',str(root)])
    if existing['status']!='package_ready':
        if engine=='faster_whisper':
            commands.append([str(python),'-m','pip','install','--disable-pip-version-check',*pip_extra,'faster-whisper','imageio-ffmpeg'])
        else:
            if os.name=='nt':commands.append([str(python),'-m','pip','install','--disable-pip-version-check','torch==2.8.0','torchaudio==2.8.0','--index-url','https://download.pytorch.org/whl/cpu'])
            commands.append([str(python),'-m','pip','install','--disable-pip-version-check',*pip_extra,'whisperx=='+VERSION,'imageio-ffmpeg'])
    worker_cmd=[str(python),str(Path(__file__).with_name('speech_worker.py')),'--prepare-resources','--engine',engine,'--cache',str(cache or root.parent/'speech-cache')]
    if cfg['hf_endpoint']:worker_cmd+=['--hf-endpoint',cfg['hf_endpoint']]
    commands.append(worker_cmd)
    for cmd in commands:
        remaining=deadline-time.monotonic()
        if remaining<=0:return {'status':'setup_timeout','engine':engine,'directory':str(root),'next_step':'保存当前环境，向老师报告；获准延长或加 --mirror cn 后继续'}
        code,out,err=run(cmd,remaining)
        if code:return {'status':'setup_failed' if code!=124 else 'setup_timeout','engine':engine,'directory':str(root),'command':cmd,'stderr':err,'stdout':out,'next_step':'停止安装并报告实际错误，不使用管理员命令；如属国内下载超时可改用 --mirror cn'}
    return probe(str(python))

def choose(python=None,timed_transcript=False,*,cpp_model=None):
    if timed_transcript:return {'backend':'timed_transcript','status':'verify_source_fingerprint','next_step':'复用同源时间字幕，跳过安装'}
    if cpp_model and not python:
        return {'backend':'whisper.cpp','status':'package_ready','model':str(cpp_model),
                'whisperx':{'status':'not_probed','next_step':'speech_runtime.py probe'},
                'next_step':'listening_pipeline.py run'}
    result=probe(python)
    backend=result.get('engine','whisperx') if result['status']=='package_ready' else 'faster_whisper'
    return {'backend':backend,'status':result['status'],'runtime':result,'next_step':result['next_step']}

def main():
    from platform_tools import force_utf8
    force_utf8();p=argparse.ArgumentParser();p.add_argument('command',choices=['probe','prepare']);p.add_argument('--python');p.add_argument('--root',default=str(runtime_root()/'speech-env'));p.add_argument('--cache');p.add_argument('--seconds',type=float,default=180);p.add_argument('--engine',choices=['faster_whisper','whisperx'],default='faster_whisper');p.add_argument('--mirror',help='可选镜像：填 cn 启用清华 pip 与 hf-mirror，或填自定义 pip 源 URL');p.add_argument('--install-approved',action='store_true');a=p.parse_args()
    if not 0<a.seconds<=1800:p.error('时间预算须为1–1800秒')
    result=probe(a.python) if a.command=='probe' else prepare(a.root,a.python,a.install_approved,a.seconds,a.cache,engine=a.engine,mirror=a.mirror)
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['status']=='package_ready' else 2
if __name__=='__main__':raise SystemExit(main())
