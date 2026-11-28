#!/usr/bin/env python3
"""Audio -> ASR/reuse -> group windows -> alignment -> question contexts -> reviewed cuts.
Automatic checks are derived from the selected exam and same-source transcript and alignment.
"""
import argparse,difflib,json,math,re,shutil,sys,time
from pathlib import Path
from types import SimpleNamespace
from audio import sha256,probe,cut
from bounded_command import run
from platform_tools import ffmpeg_bin
from speech_runtime import probe as runtime_probe

def save(path,data):Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def tokens(text):return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+",text.lower().replace('’',"'"))
def clean(text):return re.sub(r'(?m)^\s*(?:W|M|Woman|Man):\s*','',text).strip()

def read_data(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def check_aligned_group(section,group,transcript_rows,duration):
    from listening_boundaries import check_window
    group_id=section['id']
    start,end=group['start'],group['end']
    if not 0<=start<end<=duration:
        raise ValueError(f'{group_id} 的时间窗超出本次原音范围')
    paragraphs=section.get('paragraphs',[])
    try:
        boundaries=check_window(paragraphs,transcript_rows,start,end)
    except ValueError as error:
        raise ValueError(f'题组 {group_id}：{error}') from error
    words=group.get('words',[])
    script=tokens(' '.join(clean(p['text']) for p in paragraphs))
    clock=start
    timed_tokens=[]
    for word in words:
        a,b=word.get('start'),word.get('end')
        if any(type(t) not in (int,float) or not math.isfinite(t) for t in (a,b)) or not clock<=a<b<=end:
            raise ValueError(f'{group_id} 有缺失、重叠或超窗的逐词时间，需重新对齐')
        clock=b
        timed_tokens.extend((token,a,b) for token in tokens(word['word']))
    if not script or tokens(group.get('text',' '.join(clean(p['text']) for p in paragraphs)))!=script or [w[0] for w in timed_tokens]!=script:
        raise ValueError(f'{group_id} 对齐词与完整题组原文不一致，需检查缺词或串段')
    cursor=0;first_spoken=None;last_spoken=None
    for row in transcript_rows:
        if row['end']<=start or row['start']>=end:continue
        row_tokens=tokens(clean(row['text']))
        if not row_tokens:continue
        if first_spoken is None:first_spoken=row['start']
        last_spoken=row['end']
        part=timed_tokens[cursor:cursor+len(row_tokens)]
        if ([w[0] for w in part]!=row_tokens or part[0][1]<row['start']-.05 or part[-1][2]>row['end']+.05):
            raise ValueError(f"{group_id} 对齐时间与原音转写 {row['start']}–{row['end']} 秒不符")
        cursor+=len(row_tokens)
    if (cursor!=len(timed_tokens) or first_spoken is None or
            timed_tokens[0][1]-first_spoken>.51 or last_spoken-timed_tokens[-1][2]>.51):
        raise ValueError(f'{group_id} 的完整逐词时间未获同源转写支持')
    return boundaries

def assess_rows(exam,raw,aligned,source,duration):
    """Keep reproducible rows and return every unresolved question to the generator."""
    from section_kinds import is_listening
    sections=[s for s in exam['sections'] if is_listening(s)]
    if raw.get('source_audio_sha256')!=source or aligned.get('source_audio_sha256')!=source:
        return [],['转写或逐词对齐与本次原音指纹不符，请核对输入']
    if (not raw.get('segments') or raw.get('issues') or raw.get('fingerprint',{}).get('plan')
            or any('alignment_text' in row for row in raw['segments'])):
        return [],['需要完整的原始同源转写，强制对齐文本不能代替独立转写']
    groups=aligned.get('segments',[])
    ids=[s['id'] for s in sections]
    received=[g['id'] for g in groups]
    if not ids or len(set(ids))!=len(ids) or [i for i in ids if i in received]!=received:
        return [],['题组重复或顺序与所选试题不一致，请重新核对']
    by_id={g['id']:g for g in groups}
    alignment_errors={issue.get('id') for issue in aligned.get('issues') or []}
    result=[];issues=[];last_end=0;question_ids=set()
    for section in sections:
        sid=section['id'];group=by_id.get(sid)
        local_ids=[str(q['id']) for q in section.get('questions',[])]
        label=f"{sid}（题号 {', '.join(local_ids)}）"
        if not local_ids or len(local_ids)!=len(set(local_ids)) or question_ids.intersection(local_ids):
            issues.append(label+'：题号为空或重复，需核对题组映射');continue
        question_ids.update(local_ids)
        if group is None:
            issues.append(label+'：缺少独立对齐时间窗，请定位这一题组');continue
        if sid in alignment_errors:
            issues.append(label+'：逐词对齐仍有缺词或时间异常，请重新对齐本组');continue
        try:
            if group['start']<last_end:raise ValueError('时间窗与上一题组重叠')
            edges=check_aligned_group(section,group,raw['segments'],duration)
        except (ValueError,TypeError,KeyError,AttributeError) as error:
            issues.append(label+'：'+str(error));continue
        last_end=group['end']
        result.append({'id':sid,'start':group['start'],'end':group['end'],'question_ids':local_ids,
                       'text':group['text'],'words':[{k:w[k] for k in ('word','start','end')} for w in group['words']],
                       **edges,'verified':False,'verification_mode':'machine_checked',
                       'evidence':'题组原文、同源转写与完整逐词时间一致'})
        questions=question_contexts({'sections':[section]},{'segments':[group]})
        issues.extend(questions['issues'])
        for q in questions['segments']:
            q.pop('review_prompt',None)
            q.update(verification_mode='machine_checked',evidence='本题原文引句唯一定位：'+' / '.join(q['evidence_quotes']))
            result.append(q)
    if len({r['id'] for r in result})!=len(result):
        issues.append('题组和逐题片段 ID 重复，请修正题号或题组标识')
    return result,issues

def checked_rows(exam,raw,aligned,source,duration):
    rows,issues=assess_rows(exam,raw,aligned,source,duration)
    if issues:raise ValueError('待修复的听力证据：'+'；'.join(issues))
    return rows

def group_windows(exam,transcript,duration):
    """Match original texts to ordered transcript segments, keeping first repeat and alternatives."""
    rows=transcript['segments'];groups=[];problems=[];previous=0
    row_words=[tokens(clean(r['text'])) for r in rows]
    flat=[];starts={};ends={}
    for index,words in enumerate(row_words):
        if words:
            starts[len(flat)]=index;flat.extend(words);ends[len(flat)]=index
    for s in exam['sections']:
        from section_kinds import is_listening
        if not is_listening(s):continue
        text='\n'.join(clean(p['text']) for p in s.get('paragraphs',[]));needle=tokens(text)
        if not needle:problems.append(s['id']+' 没有原件听力文本：先核对自动转写，再建立题组');continue
        # Exact row-to-row matches also cover fine-grained transcripts with one timestamp per word.
        matches=[(1.0,i,ends[offset+len(needle)]) for offset,i in starts.items()
                 if rows[i]['start']>=previous-.05 and offset+len(needle) in ends
                 and flat[offset]==needle[0] and flat[offset:offset+len(needle)]==needle]
        for i,r in enumerate(rows if not matches else []):
            if r['start']<previous-.05:continue
            first=row_words[i]
            if len(set(first)&set(needle[:12]))<min(2,len(needle)):continue
            joined=[]
            for j in range(i,min(len(rows),i+60)):
                joined+=row_words[j]
                if len(joined)>len(needle)*1.5+15:break
                if len(joined)<len(needle)*.65:continue
                if len(set(row_words[j])&set(needle[-12:]))<min(2,len(needle)):continue
                score=difflib.SequenceMatcher(None,needle,joined,autojunk=False).ratio()
                if score>=.72:matches.append((score,i,j))
        if not matches:problems.append(s['id']+' 未找到可靠窗口，需核对原文与转写；未猜测秒数');continue
        matches.sort(reverse=True);best=matches[0][0]
        # Earlier occurrence among near-equal matches gives one complete reading, not two repeats.
        near=[m for m in matches if m[0]>=best-.025];score,i,j=min(near,key=lambda m:(m[1],-m[0],m[2]))
        # Padding is optional. It must not make an adjacent ASR segment ineligible.
        start=max(previous,rows[i-1]['end'] if i else 0,rows[i]['start']-.3)
        end=min(duration,rows[j+1]['start'] if j+1<len(rows) else duration,rows[j]['end']+.4)
        if groups and groups[-1]['end']>start:
            groups[-1]['end']=start
        groups.append({'id':s['id'],'start':start,'end':end,'text':text,'score':round(score,4),'verified':False,
                       'alternatives':[{'start':rows[x]['start'],'end':rows[y]['end'],'score':round(sc,4)} for sc,x,y in matches[:4]],
                       'question_ids':[str(q['id']) for q in s.get('questions',[])]})
        previous=rows[j]['end']
    return {'segments':groups,'issues':problems,'status':'windows_review_required'}

def question_contexts(exam,aligned):
    groups={g['id']:g for g in aligned['segments']};result=[];issues=[]
    for s in exam['sections']:
        if s['id'] not in groups:continue
        g=groups[s['id']];words=g.get('words',[])
        hay=[];indexes=[];previous_anchor=-1
        for k,w in enumerate(words):
            ts=tokens(w.get('word',''));hay.extend(ts);indexes.extend([k]*len(ts))
        paragraphs={p.get('id'):tokens(clean(p['text'])) for p in s.get('paragraphs',[])}
        for q in s.get('questions',[]):
            evidence=q.get('evidence',[])
            if isinstance(evidence,dict):evidence=[evidence]
            if not evidence:
                issues.append('第 '+str(q['id'])+' 题缺少原文依据，无法定位逐题片段')
                continue
            spans=[]
            for e in evidence:
                quote=tokens(e.get('quote',''))
                if e.get('paragraph_id'):
                    paragraph=paragraphs.get(e['paragraph_id'],[])
                    if not quote or not any(paragraph[i:i+len(quote)]==quote for i in range(len(paragraph)-len(quote)+1)):
                        issues.append('第 '+str(q['id'])+' 题引句与指定原文段落不符，请核对引句和段落')
                        continue
                found=[i for i in range(len(hay)-len(quote)+1) if quote and hay[i:i+len(quote)]==quote]
                if len(found)!=1:issues.append('第 '+str(q['id'])+' 题引句未唯一匹配对齐词，需核对指代、数字或重复表达');continue
                k=found[0];spans.append((indexes[k],indexes[k+len(quote)-1]))
            if not spans or len(spans)!=len(evidence):continue
            left=min(a for a,b in spans);right=max(b for a,b in spans)
            if left<=previous_anchor:
                issues.append('第 '+str(q['id'])+' 题引句与上一题重复或顺序倒置，请核对题序与引文')
                continue
            previous_anchor=left
            # Preserve complete sentence boundaries around the evidence, not isolated keywords.
            while left>0 and not re.search(r'[.!?]["\u201d\u2019]?$',words[left-1]['word']):left-=1
            while right+1<len(words) and not re.search(r'[.!?]["\u201d\u2019]?$',words[right]['word']):right+=1
            result.append({'id':'Q'+str(q['id']),'question_ids':[str(q['id'])],'group_id':s['id'],
                           'start':max(g['start'],words[left-1]['end'] if left else g['start'],words[left]['start']-.25),
                           'end':min(g['end'],words[right+1]['start'] if right+1<len(words) else g['end'],words[right]['end']+.3),
                           'context':' '.join(w['word'] for w in words[left:right+1]),'verified':False,
                           'evidence_quotes':[e.get('quote','') for e in evidence],
                           'review_prompt':'试听首尾；核对否定、因果、指代及推断所需前文，必要时扩大语境。'})
    return {'segments':result,'issues':issues,'status':'question_context_review_required'}

def timed_words_alignment(windows,transcript):
    """Reuse real word timestamps in an existing ASR transcript without starting WhisperX."""
    groups=[]
    for window in windows['segments']:
        rows=[r for r in transcript['segments'] if r['end']>window['start']+.001 and r['start']<window['end']-.001]
        if not rows:return None
        words=[]
        for row in rows:
            if isinstance(row.get('words'),list) and row['words']:
                words.extend(row['words'])
            elif len(tokens(row['text']))==1:
                words.append({'word':row['text'].strip(),'start':row['start'],'end':row['end']})
            else:
                return None
        groups.append({**{k:window[k] for k in ('id','text','start','end')},'words':words})
    return {'segments':groups,'source_audio_sha256':transcript['source_audio_sha256'],
            'status':'reused_timed_words','issues':[]}

def execute(args):
    out=Path(args.out).resolve();out.mkdir(parents=True,exist_ok=True);audio=Path(args.audio).resolve();source=sha256(audio)
    exam=getattr(args,'selected_exam',None) or json.loads(Path(args.exam).read_text(encoding='utf-8'));duration=probe(audio);log={'source_audio_sha256':source,'duration':duration,'stages':[]}
    def phase(name,status,**extra):
        log['stages'].append({'name':name,'status':status,**extra});save(out/'listening-run.json',log)
    phase('probe','passed')
    runtime=None
    if args.transcript:
        transcript=json.loads(Path(args.transcript).read_text(encoding='utf-8'))
        if transcript.get('source_audio_sha256')!=source:raise ValueError('已有转写不是本次原音，禁止复用')
        if not transcript.get('segments') or any(not 0<=r['start']<r['end']<=duration+.05 for r in transcript['segments']):raise ValueError('已有转写时间无效或超出原音')
        if Path(args.transcript).resolve()!=(out/'transcript.json').resolve():
            shutil.copyfile(args.transcript,out/'transcript.json')
        phase('transcript','reused')
    else:
        runtime=runtime_probe(args.python)
        if runtime['status']!='package_ready':phase('runtime','needs_setup',detail=runtime);return log
        phase('runtime','package_ready',python=runtime['python'])
        # First prove real short-audio processing before spending a full-paper budget.
        short=out/'smoke.wav'
        code,stdout,stderr=run([ffmpeg_bin(),'-v','error','-y','-i',str(audio),'-t','25','-ar','16000','-ac','1',str(short)],45)
        if code:raise ValueError('短音频准备失败：'+stderr)
        worker=Path(__file__).with_name('speech_worker.py')
        for name,source_file,target in [('smoke',short,out/'smoke-transcript.json'),('transcript',audio,out/'transcript.json')]:
            tick=time.monotonic();cmd=[runtime['python'],str(worker),str(source_file),'--out',str(target),'--cache',args.cache,'--model',args.model]
            code,stdout,stderr=run(cmd,args.seconds)
            if code:phase(name,'failed',command=cmd,stderr=stderr,stdout=stdout);return log
            data=json.loads(target.read_text(encoding='utf-8'))
            if not data.get('segments'):phase(name,'failed',reason='未识别出有效英文，停止整卷处理');return log
            phase(name,'passed',seconds=round(time.monotonic()-tick,2))
        transcript=json.loads((out/'transcript.json').read_text(encoding='utf-8'))
    windows=json.loads(Path(args.windows).read_text(encoding='utf-8')) if getattr(args,'windows',None) else group_windows(exam,transcript,duration)
    if getattr(args,'windows',None) and windows.get('source_audio_sha256')!=source:raise ValueError('人工修订窗口属于另一份原音')
    windows['source_audio_sha256']=source;save(out/'windows.json',windows)
    if not windows['segments']:
        phase('windows','needs_review',issues=windows['issues'] or ['本次未生成任何听力题组窗口'])
        return log
    phase('windows','needs_review' if windows['issues'] else windows['status'],issues=windows['issues'])
    aligned=timed_words_alignment(windows,transcript)
    if aligned is None:
        runtime=runtime or runtime_probe(args.python)
        if runtime['status']!='package_ready':phase('alignment','needs_setup',detail=runtime);return log
        cmd=[runtime['python'],str(Path(__file__).with_name('align_whisperx.py')),str(audio),str(out/'windows.json'),'--out',str(out/'aligned.json'),'--cache',args.cache]
        code,stdout,stderr=run(cmd,args.seconds)
        if code and (code!=2 or not (out/'aligned.json').is_file()):
            phase('alignment','failed',command=cmd,stderr=stderr,stdout=stdout);return log
        aligned=read_data(out/'aligned.json')
        if code and aligned.get('fingerprint',{}).get('plan')!=sha256(out/'windows.json'):
            phase('alignment','failed',command=cmd,stderr=stderr,stdout=stdout);return log
    else:
        save(out/'aligned.json',aligned)
    phase('alignment',aligned['status'])
    from section_kinds import is_listening
    sections=[s for s in exam['sections'] if is_listening(s)]
    rows,issues=assess_rows(exam,transcript,aligned,source,duration)
    issues=list(dict.fromkeys(windows['issues']+issues))
    questions=[r for r in rows if r.get('group_id')]
    save(out/'question-contexts.json',{'segments':questions,'issues':issues})
    expected_questions=[str(q['id']) for s in sections for q in s.get('questions',[])]
    manifest={'source_audio_sha256':source,'expected_count':len(sections)+len(expected_questions),
              'segments':rows,'issues':issues,'expected_group_ids':[s['id'] for s in sections],
              'expected_question_ids':expected_questions,'status':'listening_review_required' if issues else 'ready_to_cut'}
    manifest['machine_inputs']={
        'exam_file':str(Path(args.exam).resolve()),'exam_sha256':sha256(args.exam),
        'transcript_sha256':sha256(out/'transcript.json'),'aligned_sha256':sha256(out/'aligned.json')}
    if args.transcript:
        manifest['machine_inputs']['input_transcript_file']=str(Path(args.transcript).resolve())
    if getattr(args,'plan',None):
        manifest['machine_inputs'].update(plan_file=str(Path(args.plan).resolve()),plan_sha256=sha256(args.plan))
    save(out/'cuts-candidates.json',manifest)
    phase('contexts','needs_review' if issues else 'machine_checked',issues=issues,
          checked_group_ids=[r['id'] for r in rows if not r.get('group_id')],
          checked_question_ids=[q for r in questions for q in r['question_ids']])
    return log

def reproduce_cuts(args,manifest,source):
    folder=Path(args.manifest).resolve().parent
    inputs=manifest['machine_inputs']
    raw=Path(args.transcript) if args.transcript else folder/'transcript.json'
    aligned=folder/'aligned.json'
    exam=Path(getattr(args,'exam',None) or inputs['exam_file'])
    sources=[(exam,'exam_sha256'),(raw,'transcript_sha256'),(aligned,'aligned_sha256')]
    if not args.transcript and inputs.get('input_transcript_file'):
        original_transcript=Path(inputs['input_transcript_file'])
        if original_transcript!=raw:sources.append((original_transcript,'transcript_sha256'))
    plan=Path(getattr(args,'plan',None) or inputs['plan_file']) if 'plan_sha256' in inputs else None
    if plan:sources.append((plan,'plan_sha256'))
    for file,key in sources:
        if not file.is_file() or sha256(file)!=inputs.get(key):
            raise ValueError(f'{file.name} 缺失或已更改，请用当前试题与原音重新运行 run')
    selected=read_data(exam)
    if plan:
        from preferences import apply_plan
        selected=apply_plan(selected,read_data(plan))
    computed=checked_rows(selected,read_data(raw),read_data(aligned),source,probe(args.audio))
    candidates=manifest.get('segments',[])
    if len(candidates)!=len(computed) or any(
            any(r.get(k)!=v for k,v in expected.items() if k not in ('evidence','verified','verification_mode'))
            for r,expected in zip(candidates,computed)):
        raise ValueError('候选清单的题号、引文或边界与重新计算的结果不一致，请修正材料后重新运行 run')
    return computed,raw

def finalize(args):
    root=Path(args.out);manifest=json.loads(Path(args.manifest).read_text(encoding='utf-8'));source=sha256(args.audio)
    if manifest.get('source_audio_sha256')!=source:raise ValueError('切片清单与本次原音不符')
    machine='machine_inputs' in manifest
    if machine:
        rows,transcript=reproduce_cuts(args,manifest,source)
    else:
        rows=manifest.get('segments',[])
        transcript=Path(args.transcript) if args.transcript else None
    if transcript and json.loads(transcript.read_text(encoding='utf-8')).get('source_audio_sha256')!=source:
        raise ValueError('转写文件与本次原音不符；请使用同源的 aligned.json 或 transcript.json')
    if set(manifest.get('expected_group_ids',[]))!={r['id'] for r in rows if not r.get('group_id')} or set(manifest.get('expected_question_ids',[]))!={str(q) for r in rows if r.get('group_id') for q in r.get('question_ids',[])}:raise ValueError('已核对清单遗漏题组或题号，不能交付完整精听')
    if not rows or manifest.get('issues'):raise ValueError('切片清单还有未解决问题，不能交付')
    if not machine:
        for row in rows:
            if row.get('verified') is not True or len(row.get('evidence','').strip())<12:raise ValueError('片段 '+str(row.get('id'))+' 尚未记录实际试听与题意核对；也可重新 run 并用同源机器证据核验')
    root.mkdir(parents=True,exist_ok=True)
    groups=[r for r in rows if not r.get('group_id')]
    questions=[r for r in rows if r.get('group_id')]
    if not groups or not questions:raise ValueError('缺少整段或逐题清单，不能标完整精听')
    results={}
    for kind,subset,dest in [('text',groups,root),('question',questions,root/'questions')]:
        path=root/(kind+'-reviewed.json');save(path,{'kind':kind,'expected_count':len(subset),'segments':subset})
        results[kind]=cut(SimpleNamespace(input=args.audio,manifest=str(path),out=str(dest),transcript=str(transcript) if transcript else None,allow_unverified=False,resume=True,jobs=2,threads=2),
                          checked_rows=subset if machine else None)
    if transcript and transcript.resolve()!=(root/'transcript.json').resolve():
        shutil.copy2(transcript,root/'transcript.json')
    return {'status':'cuts_machine_checked' if machine else 'cuts_verified_by_record','out':str(root),'cuts':results,'note':'继续 build.py、浏览器播放与交付验收'}

def main():
    from platform_tools import force_utf8
    force_utf8();p=argparse.ArgumentParser();p.add_argument('command',choices=['run','cut']);p.add_argument('--audio',required=True);p.add_argument('--out',required=True);p.add_argument('--exam');p.add_argument('--plan');p.add_argument('--source-ledger');p.add_argument('--transcript');p.add_argument('--python');p.add_argument('--manifest');p.add_argument('--windows',help='核对或规范化后的同源窗口；不重新计算候选');p.add_argument('--cache',default='.listening-cache');p.add_argument('--model',default='base.en');p.add_argument('--seconds',type=float,default=600);a=p.parse_args()
    try:
        if not 0<a.seconds<=3600:raise ValueError('运行预算须为1–3600秒')
        if a.command=='run' and not a.exam:raise ValueError('请用 --exam 提供本次听力原文与题目')
        if a.command=='cut' and not a.manifest:raise ValueError('请用 --manifest 提供 run 生成的 cuts-candidates.json 或已有核对清单')
        if a.command=='run':
            if not a.plan or not a.source_ledger:raise ValueError('听力处理前请先记录老师的选择，并提供 --plan 和 --source-ledger')
            import task_contract
            from preferences import apply_plan
            from section_kinds import is_listening
            data=json.loads(Path(a.plan).read_text(encoding='utf-8'));contract=task_contract.validate(data,a.source_ledger)
            if not any(m['role']=='audio' and m['sha256']==sha256(a.audio) for m in contract['materials']):raise ValueError('原音未绑定本次已确认计划，请先核对材料')
            a.selected_exam=apply_plan(json.loads(Path(a.exam).read_text(encoding='utf-8')),data)
            a.selected_exam['sections']=[s for s in a.selected_exam['sections'] if is_listening(s)]
            if not a.selected_exam['sections']:raise ValueError('老师本次未选择听力，不启动音频处理')
        r=execute(a) if a.command=='run' else finalize(a);print(json.dumps(r,ensure_ascii=False,indent=2));return 2 if any(x.get('status') in ('failed','needs_setup','needs_review') for x in r.get('stages',[])) else 0
    except (OSError,ValueError,KeyError,AssertionError) as e:p.exit(1,'ERROR: '+str(e)+'\n')
if __name__=='__main__':raise SystemExit(main())
