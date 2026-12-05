#!/usr/bin/env python3
"""Wire audio bundle output into exam data so listening always reaches the lesson.

Shared by build.py and quality_gate.py: the standalone gate must see exactly the same audio
state as the build, otherwise it reports a missing-listening error that the build would fix.
"""
import hashlib,json,os
from functools import lru_cache
from pathlib import Path
from audio import AUDIO_COPY_SUFFIXES
import section_kinds

def sha256(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1<<20),b''):h.update(block)
    return h.hexdigest()

def rel(target,base):
    target=str(Path(target).resolve());base=str(Path(base).resolve())
    try:return os.path.relpath(target,base).replace(os.sep,'/')
    except ValueError:return target.replace(os.sep,'/')  # different drives on Windows

def audio_material_hashes(plan):
    hashes=set()
    for row in (plan or {}).get('materials',[]):
        value=str(row.get('sha256') or '').lower()
        if row.get('role')=='audio' and len(value)==64 and all(char in '0123456789abcdef' for char in value):
            hashes.add(value)
    return hashes

def bundle_dir(src_dir,explicit=None,source_hashes=None):
    if explicit:
        path=Path(explicit).resolve();assert path.is_dir(),f'音频目录不存在：{explicit}';return path
    candidates=[base/name for name in ('audio-work','audio-out','listening-work','audio')
                for base in (src_dir,src_dir.parent) if (base/name/'segments.json').is_file()]
    if not source_hashes:return next(iter(candidates),None)
    legacy=[]
    for directory in candidates:
        try:manifest=json.loads((directory/'segments.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):continue
        if not isinstance(manifest,dict) or manifest.get('kind','text')!='text':continue
        fingerprint=manifest.get('source_audio_sha256')
        if fingerprint in source_hashes:return directory
        if not fingerprint:legacy.append((directory,manifest))
    # Older manifests may predate source_audio_sha256. Match the current bytes of the
    # recording the bundle actually contains before choosing it for a registered task.
    digest=lru_cache(maxsize=None)(sha256)
    for directory,manifest in legacy:
        full=(directory/(manifest.get('full_audio') or '')).resolve()
        if full.is_file() and digest(full) in source_hashes:return directory
    return None

def read_segments(path,kind):
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    assert data.get('kind',kind)==kind,f'{path} 不是 {kind} 类型的切段清单'
    return data

def question_bundle(directory):
    if directory is None:return None
    for candidate in [directory/'questions'/'segments.json',directory/'segments-questions.json',directory/'questions.json']:
        if candidate.is_file():return candidate
    return None

def find_transcript(directory,src_dir,full,source_hash=None):
    """Pick the transcript whose source_audio_sha256 matches this exact recording.

    算不出本次录音的指纹时（整卷原音缺失）不猜：宁可这一节没有转写指针，也不把另一段录音的转写挂上来。
    """
    target=source_hash or (sha256(full) if full and Path(full).is_file() else None)
    if target is None:return None
    candidates=[]
    if directory:
        candidates+=[directory/'transcript.json',directory.parent/'transcript.json']
        candidates+=sorted(directory.parent.glob('*/transcript.json'))+sorted(directory.glob('*/transcript.json'))
    candidates+=sorted(Path(src_dir).glob('*/transcript.json'))
    for candidate in dict.fromkeys(candidates):
        if not candidate.is_file():continue
        try:data=json.loads(candidate.read_text(encoding='utf-8'))
        except (OSError,ValueError):continue
        if data.get('source_audio_sha256')==target:return candidate
    return None

def bundle_recording(document,src_dir,directory,manifest,digest):
    """Resolve the exact recording behind the cuts, including inputs cut into full.mp3."""
    expected=manifest.get('source_audio_sha256')
    full=(directory/manifest['full_audio']).resolve()
    named=document.get('full_audio_source') or document.get('full_audio')
    declared=(Path(src_dir)/named).resolve() if named else None
    previous=document.get('audio_bundle_source_sha256')
    if expected and declared and declared.is_file() and digest(declared)!=expected:
        if not previous or digest(declared)!=previous:
            raise ValueError('题稿指定的整卷录音与切片清单不一致，请选择本卷对应的音频目录')
        declared=None  # a generated binding is being replaced with a different recording
    if expected and full.is_file() and digest(full)!=expected:
        original=(directory/(manifest.get('source') or '')).resolve()
        if manifest.get('source') and full.name=='full.mp3' and original.suffix.lower() not in AUDIO_COPY_SUFFIXES:
            full=next((p for p in (declared,original) if p and p.is_file() and digest(p)==expected),full)
        if digest(full)!=expected:
            raise ValueError('题组清单与当前整卷原音指纹不符，请重新选择同源切片目录')
    if not full.is_file() and declared and declared.is_file() and expected and digest(declared)==expected:
        full=declared
    if full.is_file() and (previous or not declared or not declared.is_file()):
        path=rel(full,src_dir)
        if path!=document.get('full_audio'):
            document['full_audio']=path
            document.pop('full_audio_source',None)
        if expected:document['audio_bundle_source_sha256']=expected
        else:document.pop('audio_bundle_source_sha256',None)
    return full

def section_segment(section,segments_by_id,only_section):
    sid=str(section['id'])
    wanted={str(q['id']) for q in section.get('questions',[])}
    segment=segments_by_id.get(sid)
    if segment is None and wanted:
        matches=[row for row in segments_by_id.values()
                 if wanted.intersection(str(q) for q in row.get('question_ids',[]))]
        if len(matches)>1:
            raise ValueError(f'{sid} 的题号跨越多个切片清单题组，请核对分组后重新切分')
        if matches:segment=matches[0]
    if segment is None and only_section and len(segments_by_id)==1:
        segment=next(iter(segments_by_id.values()))
    if segment and segment.get('question_ids') and not wanted.issubset(str(q) for q in segment['question_ids']):
        raise ValueError(f'{sid} 的题号与切片清单的题组不一致，请核对分组')
    return segment

def wire_audio(d,src_dir,directory):
    """Fill every audio path from the bundle so listening always reaches the HTML."""
    report={'bundle':str(directory) if directory else None,'sections':[],'pending':[],'questions_with_clip':0,'mode':None}
    listening=[s for s in d.get('sections',[]) if section_kinds.is_listening(s)]
    if not listening:return report
    text_bundle=read_segments(directory/'segments.json','text') if directory and (directory/'segments.json').is_file() else None
    qpath=question_bundle(directory)
    question_bundle_data=read_segments(qpath,'question') if qpath else None
    digest=lru_cache(maxsize=None)(sha256)
    group_hash=(text_bundle or {}).get('source_audio_sha256')
    question_hash=(question_bundle_data or {}).get('source_audio_sha256')
    if group_hash and question_hash and group_hash!=question_hash:
        raise ValueError('题组与逐题切片来自不同原音，请用同一份录音重新生成逐题清单')
    if not group_hash and question_hash:
        named=d.get('full_audio_source') or d.get('full_audio')
        declared=(Path(src_dir)/named).resolve() if named else None
        if declared and declared.is_file() and digest(declared)!=question_hash:
            raise ValueError('逐题清单与题稿的整卷原音指纹不符，请重新选择逐题切片')
    transcript=None
    if text_bundle:
        full=bundle_recording(d,src_dir,directory,text_bundle,digest)
        full_on_disk=full.is_file()
        transcript=find_transcript(directory,src_dir,full,digest(full) if full_on_disk else None)
        if transcript is None:
            why=('切段清单写的整卷原音不在磁盘上（'+str(full)+'），无法核对转写来自哪段录音' if not full_on_disk
                 else '附近的转写都不是这段原音产生的（source_audio_sha256 不匹配）')
            report['pending'].append('未附转写证据：'+why+'；请恢复原音或重跑转写后再交付')
    segments_by_id={str(s['id']):s for s in (text_bundle or {}).get('segments',[])}
    group_ids={}
    for section in listening:
        old=section.get('audio_alignment') or {}
        already_wired=section.get('audio') and section.get('audio_scope')!='full_paper' and old.get('mode')!='unsegmented'
        if already_wired and not (text_bundle and old.get('bundle_source_sha256')):continue
        segment=section_segment(section,segments_by_id,len(listening)==1)
        if old.get('bundle_source_sha256'):
            for question in section.get('questions',[]):
                if (question.get('audio_context') or {}).get('bundle_source_sha256'):
                    for key in ('audio','audio_duration','audio_context'):question.pop(key,None)
        if segment:
            group_ids[section['id']]=str(segment['id'])
            section['audio']=rel(directory/segment['audio'],src_dir)
            section['audio_duration']=round(float(segment.get('duration') or 0),3)
            section['audio_scope']='text'
            machine=text_bundle.get('verification_mode')=='machine_checked' and segment.get('verification_mode')=='machine_checked'
            alignment={'mode':text_bundle.get('verification_mode'),'boundary':'machine_checked' if machine else ('verified' if segment.get('verified') else 'auto_silence'),
                       'full_start':segment['start'],'full_end':segment['end'],
                       'opening_quote':segment.get('opening_quote',''),'closing_quote':segment.get('closing_quote',''),
                       'transcript_text':segment.get('transcript_text','')}
            if group_hash:alignment['bundle_source_sha256']=group_hash
            if machine:alignment['words']=segment.get('words',[])
            if transcript:
                alignment['transcript_file']=rel(transcript,src_dir)
                alignment['transcript_sha256']=digest(transcript)
            # 不补默认值：清单没声明 verification_mode 时不替它写 verified（页面按 mode=unsegmented 标「整卷原音」，凭空补 verified 会让页面看不出未核对）。
            section['audio_alignment']={k:v for k,v in alignment.items() if v not in ('',None)}
            if 'mode' not in section['audio_alignment']:
                report['pending'].append(f"{section['id']}：切段清单没有声明 verification_mode，无法说明切点是人工核对还是静音自动分段；页面按 boundary 显示，边界核对责任不清")
            report['sections'].append({'section':section['id'],'mode':'text_clip','file':segment['audio'],'verification':'machine_checked' if machine else segment.get('verified')})
            if not machine and not segment.get('verified'):
                report['pending'].append(f"{section['id']}：边界来自静音自动分段，请先核对同源转写与时间窗")
        elif d.get('full_audio'):
            section['audio']=d['full_audio'];section['audio_scope']='full_paper'
            section['audio_alignment']={'mode':'unsegmented','boundary':'not_split'}
            report['sections'].append({'section':section['id'],'mode':'full_paper','file':d['full_audio'],'verification':False})
            report['pending'].append(f"{section['id']}：未分段，HTML 使用整卷原音，标注为「整卷原音（未分段）」")
    if question_bundle_data:
        qmap={}
        for row in question_bundle_data['segments']:
            qids=row.get('question_ids') or [str(row['id']).removeprefix('Q')]
            for qid in map(str,qids):
                if qid in qmap:
                    raise ValueError(f'第 {qid} 题对应多份逐题切片，请核对逐题清单')
                qmap[qid]=row
        question_dir=qpath.parent
        for section in listening:
            align=section.get('audio_alignment') or {}
            sid=section['id']
            for q in section.get('questions',[]):
                segment=qmap.get(str(q['id']))
                if not segment:continue
                if segment.get('group_id') and str(segment['group_id']) not in (str(sid),group_ids.get(sid)):
                    raise ValueError(f"第 {q['id']} 题的切片所属题组与题稿不一致，请重建逐题清单")
                q['audio']=rel(question_dir/segment['audio'],src_dir)
                duration=round(float(segment.get('duration') or 0),3);q['audio_duration']=duration
                group_start=align.get('full_start')
                if group_start is None:group_start=0 if section.get('audio_scope')=='full_paper' else segment['start']
                group_end=align.get('full_end')
                if segment['start']<group_start-.001 or (group_end is not None and segment['end']>group_end+.001):
                    raise ValueError(f"第 {q['id']} 题的原音时间窗超出所属题组，请重新核对切片")
                start=round(max(0.0,segment['start']-group_start),3)
                end=round(segment['end']-group_start,3)
                reason=(q.get('audio_context') or {}).get('selection_reason') or segment.get('evidence') or '按题意保留本题所需完整语境'
                q['audio_context']={'text_id':section['id'],'start':start,'end':end,'selection_reason':reason}
                if question_hash:q['audio_context']['bundle_source_sha256']=question_hash
                if question_bundle_data.get('verification_mode')=='machine_checked' and segment.get('verification_mode')=='machine_checked':
                    q['audio_context'].update(verification_mode='machine_checked',evidence_quotes=segment.get('evidence_quotes',[]),
                                              context=segment.get('context',''),full_start=segment['start'],full_end=segment['end'])
                report['questions_with_clip']+=1
    if text_bundle:report['mode']=text_bundle.get('verification_mode')
    if report['mode']=='auto_silence':report['pending'].append('全套边界来自静音自动分段，请在生成侧核对题组原文、同源转写和边界，具体异常写入 qa-report')
    if report['mode']=='unsegmented' or any(x['mode']=='full_paper' for x in report['sections']):
        report['pending'].append('听力未分段：成品可用，但逐题复听与精听挖空依赖人工拖动，交付说明要写清')
    return report
