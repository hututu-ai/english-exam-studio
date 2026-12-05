#!/usr/bin/env python3
"""Run in the isolated speech interpreter (faster-whisper or WhisperX). No API key required."""
import argparse,json,os
from pathlib import Path

def _pick_engine(requested):
    if requested in ('faster_whisper','whisperx'):return requested
    try:
        import whisperx  # noqa: F401
        return 'whisperx'
    except ImportError:
        pass
    try:
        import faster_whisper  # noqa: F401
        return 'faster_whisper'
    except ImportError:
        raise ValueError('当前环境既没有 faster-whisper 也没有 whisperx；请先运行 speech_runtime.py prepare') from None

def _run_faster_whisper(a,cache):
    from faster_whisper import WhisperModel
    model=WhisperModel(a.model,device='cpu',compute_type='int8',cpu_threads=4,download_root=str(cache/'asr'))
    if a.prepare_resources:
        print(json.dumps({'status':'faster_whisper_resources_ready','model':a.model}));return
    if not a.audio or not a.out:raise ValueError('转写需要 audio 和 --out')
    raw_segments,_=model.transcribe(str(a.audio),language='en',vad_filter=True,word_timestamps=True)
    segments=[]
    for seg in raw_segments:
        text=(seg.text or '').strip()
        if not text:continue
        words=[]
        for w in (getattr(seg,'words',None) or []):
            token=(getattr(w,'word','') or '').strip()
            if not token:continue
            start=round(float(w.start),3);end=round(float(w.end),3)
            if end<=start:end=round(start+0.02,3)
            words.append({'word':token,'start':start,'end':end})
        s_start=round(float(seg.start),3);s_end=round(float(seg.end),3)
        if s_end<=s_start:s_end=round(s_start+0.05,3)
        segments.append({'start':s_start,'end':s_end,'text':text,'words':words})
    from audio import sha256
    result={'segments':segments,'source_audio_sha256':sha256(a.audio),'backend':'faster_whisper','model':a.model,'word_timestamps':True,'alignment_review':'pending'}
    Path(a.out).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')

def _run_whisperx(a,cache):
    import torch,whisperx
    torch.set_num_threads(4)
    if a.prepare_resources:
        import nltk
        target=cache/'nltk';target.mkdir(parents=True,exist_ok=True)
        if not (target/'tokenizers/punkt_tab/english').is_dir():
            if not nltk.download('punkt_tab',download_dir=str(target),quiet=True,raise_on_error=True):raise ValueError('分句资源下载失败')
        whisperx.load_align_model(language_code='en',device='cpu',model_dir=str(cache/'align'))
        print(json.dumps({'status':'alignment_resources_ready'}));return
    if not a.audio or not a.out:raise ValueError('转写需要 audio 和 --out')
    model=whisperx.load_model(a.model,'cpu',compute_type='int8',language='en',vad_method='silero',download_root=str(cache/'asr'))
    audio=whisperx.load_audio(a.audio);result=model.transcribe(audio,batch_size=4,language='en')
    from audio import sha256
    result.update(source_audio_sha256=sha256(a.audio),backend='whisperx',model=a.model,alignment_review='pending')
    Path(a.out).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')

def main():
    from platform_tools import force_utf8
    force_utf8()
    p=argparse.ArgumentParser();p.add_argument('audio',nargs='?');p.add_argument('--out');p.add_argument('--prepare-resources',action='store_true');p.add_argument('--cache',required=True);p.add_argument('--model',default='base.en');p.add_argument('--engine',choices=['auto','faster_whisper','whisperx'],default='auto');p.add_argument('--hf-endpoint');a=p.parse_args()
    cache=Path(a.cache).resolve();cache.mkdir(parents=True,exist_ok=True)
    os.environ['HF_HOME']=str(cache/'hf');os.environ['TORCH_HOME']=str(cache/'torch');os.environ['NLTK_DATA']=str(cache/'nltk')
    os.environ['HF_HUB_DOWNLOAD_TIMEOUT']='45';os.environ['HF_HUB_ETAG_TIMEOUT']='20'
    if a.hf_endpoint:os.environ['HF_ENDPOINT']=a.hf_endpoint
    engine=_pick_engine(a.engine)
    if engine=='faster_whisper':_run_faster_whisper(a,cache)
    else:_run_whisperx(a,cache)
if __name__=='__main__':main()
