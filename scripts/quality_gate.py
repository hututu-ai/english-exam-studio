#!/usr/bin/env python3
"""Audit source fidelity and delivery blockers separately from HTML structure."""
import argparse,json,re,difflib,subprocess
from pathlib import Path
from audio_wiring import audio_material_hashes, bundle_dir, wire_audio, sha256 as digest
from answers import answer_match
from listening_boundaries import inspect as inspect_boundaries, machine_claim
import section_kinds
from platform_tools import force_utf8, ffprobe_bin

def norm(t):return re.sub(r'\s+',' ',str(t).translate(str.maketrans({'“':'"','”':'"','‘':"'",'’':"'"}))).strip()
def answers(v):return sorted(norm(x) for x in (v if isinstance(v,list) else [v]))
def audit_exam(d,base,ledger_path=None,answer_key=None,audio_bundle=None):
    base=Path(base);issues=[];warnings=[]
    fingerprints={}
    def file_digest(path):
        stat=path.stat()
        key=(path.resolve(),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
        if key not in fingerprints:
            fingerprints[key]=digest(path)
        return fingerprints[key]
    def add(code,location,message):issues.append({'code':code,'location':location,'message':message})
    def warn(code,location,message):warnings.append({'code':code,'location':location,'message':message})
    ledger_path=Path(ledger_path) if ledger_path is not None else base/'source-ledger.json'
    ledger=json.loads(ledger_path.read_text(encoding='utf-8')) if ledger_path.is_file() else None
    registered_audio=audio_material_hashes({'materials':(ledger or {}).get('sources',[])})
    audio_report=None
    listening=[s for s in d.get('sections',[]) if section_kinds.is_listening(s)]
    bindings={(s.get('audio_alignment') or {}).get('bundle_source_sha256') for s in listening}-{None}
    stale_bindings=registered_audio and not bindings.issubset(registered_audio)
    needs_wiring=stale_bindings or any(not s.get('audio') or s.get('audio_scope')=='full_paper' for s in listening)
    if listening and (audio_bundle or needs_wiring):
        known=registered_audio
        if not known and not audio_bundle:
            original=base/(d.get('full_audio_source') or d.get('full_audio') or '')
            if original.is_file():known={file_digest(original)}
        directory=bundle_dir(base,audio_bundle,known)
        if directory:audio_report=wire_audio(d,base,directory)
    secs=d.get('sections',[]);numeric=[int(q['id']) for s in secs for q in s.get('questions',[]) if str(q.get('id','')).isdigit()]
    if numeric!=sorted(numeric):add('question_order','sections','章节/题目顺序未按原卷题号递增；禁止按字符串排序 L1,L10,L2')
    candidates=[s for s in secs if machine_claim(s) or (s.get('audio_alignment') or {}).get('boundary')=='auto_silence']
    checks=inspect_boundaries({**d,'sections':candidates},base,confined=False)
    boundary_checks={row['section_id']:row for row in checks['sections']}
    if ledger is None:add('source_ledger_missing','sources','缺少独立核对的 source-ledger.json；先读取原卷和答案，不能从成品反向生成台账')
    else:
        sources=ledger.get('sources',[])
        if any(q.get('answer_status')=='official' for s in secs for q in s.get('questions',[])) and not any(x.get('role')=='answers' for x in sources):add('official_answer_file','sources','官方答案必须关联role=answers的原始答案文件')
        if not sources:add('source_files_missing','sources','台账必须保留原始材料路径、用途和SHA256')
        for source in sources:
            pages=source.get('pages') or []
            if pages:
                # 图片版材料：逐页核对，并重算集合指纹，防止换页、重拍或漏页后仍按旧台账交付。
                if source.get('kind')!='image_pages':add('source_pages_kind',source.get('path',''),'声明 pages 的原始材料应带 kind=image_pages（由 scripts/image_pages.py 生成）')
                for page in pages:
                    page_path=ledger_path.parent/page.get('path','')
                    if not page_path.is_file() or file_digest(page_path)!=page.get('sha256'):
                        add('source_page_hash',f"{source.get('path','')}#{page.get('index')}",'原卷图片缺失、被替换或重拍，指纹不符')
                try:
                    from image_pages import page_set_digest
                    if page_set_digest(pages)!=source.get('sha256'):add('source_pages_digest',source.get('path',''),'图片集合指纹与登记不一致：页顺序或内容被改动过')
                except ImportError:pass
                if source.get('layout')=='spread':
                    warn('source_spread_pages',source.get('path',''),
                         f"原卷是跨页照片：{source.get('page_count')} 张图共 {source.get('logical_pages')} 页（一张图并排两页），逐页核对题号与漏页时必须左右页分别看")
            else:
                path=ledger_path.parent/source.get('path','')
                if not path.is_file() or file_digest(path)!=source.get('sha256'):add('source_hash',source.get('path',''),'原始材料缺失或指纹不符')
        original=d.get('full_audio_source') or d.get('full_audio')
        if listening and original and registered_audio:
            path=base/original
            if not path.is_file() or file_digest(path) not in registered_audio:
                add('audio_source_not_registered','full_audio','课件整卷录音与原件台账登记的指纹不符')
        expected=ledger.get('sections',[])
        scope=d.get('generation_scope',{})
        if scope.get('partial'):
            wanted=scope.get('section_ids',[])
            if not wanted or any(sid not in [s['id'] for s in expected] for sid in wanted):add('invalid_scope','sections','选择范围不在原件台账内')
            expected=[s for s in expected if s['id'] in wanted]
        if [s.get('id') for s in expected]!=[s.get('id') for s in secs]:add('source_section_order','sections','与源材料台账中的章节顺序或覆盖不一致')
        actual={s.get('id'):s for s in secs}
        for src in expected:
            sid=src['id'];s=actual.get(sid)
            if not s:continue
            if s.get('kind')!=src.get('kind'):add('source_kind',sid,'题型与原卷台账不符')
            pa=[norm(p.get('text','')) for p in s.get('paragraphs',[])];ps=[norm(p.get('text','')) for p in src.get('paragraphs',[])]
            if pa!=ps:add('source_paragraphs',sid,'原文内容、段落边界或写作任务与台账不符；禁止合段、漏词数要求或把范文混入原文')
            qs={str(q['id']):q for q in s.get('questions',[])}
            if list(qs)!=[str(q['id']) for q in src.get('questions',[])]:add('source_questions',sid,'题号或题目顺序与台账不符')
            for sq in src.get('questions',[]):
                qid=str(sq['id']);q=qs.get(qid)
                if not q:continue
                for field in ['stem','options']:
                    if field in sq:
                        a=q.get(field);b=sq[field]
                        same={k:norm(v) for k,v in a.items()}=={k:norm(v) for k,v in b.items()} if isinstance(a,dict) and isinstance(b,dict) else norm(a)==norm(b)
                        if not same:add('source_'+field,qid,'题干或选项与原卷台账不符')
                if 'answer' in sq and answers(q.get('answer'))!=answers(sq['answer']):add('official_answer_mismatch',qid,'答案或可接受变体与原始答案台账不一致')
                if q.get('answer_status')=='official' and ('answer' not in sq or sq.get('answer_status')!='official' or not sq.get('answer_reference')):add('answer_provenance',qid,'官方答案缺少独立原件页码/位置依据')
    for s in secs:
        sid=s['id'];kind=s['kind'];pars=s.get('paragraphs',[]);qs=s.get('questions',[])
        preset=section_kinds.preset(s);form=section_kinds.shape(s)
        if form['passage'] and not form['writing']:
            if any('\n' in p.get('text','').strip() for p in pars):add('collapsed_paragraphs',sid,'一条paragraph含多个换行段落，无法逐段翻译或准确定位，请保留原卷真实段落')
            if len(pars)>=3 and s.get('structure') and len(s.get('structure',[]))<2:add('structure_too_generic',sid,'多段文章只有一张覆盖全文的结构卡，请分析真实段落功能和推进关系')
        for row in s.get('structure',[]):
            if re.search(r'全文共\s*\d+\s*段.{0,50}(顺序逐段|逐段精读)',row.get('analysis','')):add('structure_placeholder',sid,'篇章结构仅描述段数，未给出实际结构分析')
        for p in pars:
            text=p.get('text','')
            for q in qs:
                if preset=='grammar' and isinstance(q.get('answer'),str):
                    if re.search(r'\{\{'+re.escape(str(q['id']))+r'\}\}\s*'+re.escape(q['answer'])+r'\b',text,re.I):add('answer_leaked_in_source',str(q['id']),'原文空格后重复出现答案，回填会重复，请核对原卷')
            if form['writing'] and (p.get('role')=='model' or len(norm(text))>60 and norm(text) in norm(s.get('teacher_model',''))):add('model_in_source',sid,'教学范文混入原卷区域，必须放teacher_model并按需展开')
        if section_kinds.is_listening(s):
            if len(pars)==1 and (pars[0].get('speaker')=='M/W' or re.search(r'\bM\s*:',pars[0].get('text','')) and re.search(r'\bW\s*:',pars[0].get('text',''))):add('dialogue_collapsed',sid,'多说话者对话合成一个段落，请按话轮保存说话者、原文与翻译')
            audio=base/s.get('audio','');same=[];whole_ranges=[]
            audio_size=audio.stat().st_size if audio.is_file() else None
            for q in qs:
                qa=base/q.get('audio','');ctx=q.get('audio_context',{})
                if audio_size is not None and qa.is_file() and qa.stat().st_size==audio_size:
                    if file_digest(audio)==file_digest(qa):same.append(str(q['id']))
                if ctx.get('start')==0 and isinstance(ctx.get('end'),(int,float)) and abs(ctx['end']-s.get('audio_duration',-100))<.25:whole_ranges.append(str(q['id']))
                if re.search(r'教师.{0,8}(快进|拖动)|自行.{0,8}(快进|定位)',ctx.get('selection_reason','')):add('manual_audio_workaround',str(q['id']),'不能让老师自行拖动来代替逐题切割')
            result=boundary_checks.get(str(sid),{})
            if len(qs)>1 and (len(same)==len(qs) or len(whole_ranges)==len(qs)):
                # Different evidence phrases can require the same full sentence. Only clear the
                # clone guard when every question's anchors, bounds and actual audio were rechecked.
                checked_ids={row['question_id'] for row in result.get('question_clips',[])}
                if result.get('status')!='machine_checked' or checked_ids!={str(q['id']) for q in qs}:
                    add('question_audio_cloned',sid,'本组所有题后音频均复制整段或覆盖完整Text；文件数不证明逐题切割完成')
            alignment=s.get('audio_alignment')
            if not s.get('audio'):
                if s.get('audio_note'):warn('listening_audio_not_provided',sid,'未提供听力音频：'+str(s['audio_note'])+'；HTML 会显示该说明，交付文件里要写明缺项')
                else:add('listening_audio_absent',sid,'听力章节没有任何音频，成品里听力不会出现；按 SKILL.md 三档降级之一补齐')
            elif not alignment:add('audio_alignment_missing',sid,'缺少与原音转写对应的切点、首尾原句和转写证据')
            elif alignment.get('mode')=='unsegmented':
                warn('audio_unsegmented',sid,'听力未分段：HTML 使用整卷原音并标注「整卷原音（未分段）」，逐题复听与精听挖空需人工拖动；交付说明必须写明')
            else:
                # boundary 必须写明：页面会区分静音自动分段和整卷未分段，缺省不写等于让页面显示成已核对（schema 要求这个字段）。
                boundary=alignment.get('boundary')
                if result.get('status')=='machine_checked':continue
                if machine_claim(s):
                    add('audio_machine_boundary',sid,result.get('reason','缺少可重算的边界证据'))
                    continue
                if boundary not in ('verified','auto_silence'):
                    add('audio_alignment_boundary_missing',sid,'对齐缺少 boundary 或取值不认识：请写明切点是人已逐段试听核对（verified）还是静音自动分段（auto_silence）；不写会让页面看起来像已核对')
                    boundary='auto_silence'
                path=base/alignment.get('transcript_file','');start=alignment.get('full_start');end=alignment.get('full_end');whole=' '.join(p.get('text','') for p in pars)
                if not isinstance(start,(int,float)) or not isinstance(end,(int,float)) or not 0<=start<end:add('audio_source_window',sid,'原音切点无效');continue
                try:
                    probe=subprocess.run([ffprobe_bin(),'-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(audio)],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30,check=True)
                    duration=float(probe.stdout)
                except (OSError,ValueError,subprocess.CalledProcessError,subprocess.TimeoutExpired):add('audio_probe',sid,'无法测量实际音频时长');continue
                if abs(duration-(end-start))>.3:add('audio_source_duration',sid,'整段实际时长与原音切点不符')
                if not path.is_file():
                    if boundary=='auto_silence':warn('audio_alignment_auto_silence',sid,'缺少同源时间转写，生成端先补齐该组证据并重新核验');continue
                    add('audio_transcript_hash',sid,'转写证据缺失');continue
                if file_digest(path)!=alignment.get('transcript_sha256'):add('audio_transcript_hash',sid,'转写证据指纹不符');continue
                tr=json.loads(path.read_text(encoding='utf-8'));full=base/(d.get('full_audio_source') or d.get('full_audio',''))
                if not full.is_file() or tr.get('source_audio_sha256')!=file_digest(full):add('transcript_source_audio',sid,'转写未关联到本卷完整原音指纹')
                if boundary=='auto_silence':warn('audio_alignment_auto_silence',sid,'切点由静音自动分段产生，生成端须先重新对齐该组并在 qa-report.md 记录未解决问题')
                selected=[r for r in tr.get('segments',[]) if r.get('end',0)>start and r.get('start',0)<end]
                for key,rows in [('opening_quote',selected[:2]),('closing_quote',selected[-2:])]:
                    quote=alignment.get(key,'');spoken=' '.join(r.get('text','') for r in rows)
                    words=lambda t:re.findall('[a-z]+',t.lower())
                    a=words(quote);b=words(spoken)
                    score=max((difflib.SequenceMatcher(None,a,b[i:i+len(a)]).ratio() for i in range(max(1,len(b)-len(a)+1))),default=0)
                    if len(a)<3 or norm(quote) not in norm(whole) or score<.65:
                        message='首尾原句未与实际切点转写匹配：'+key
                        (warn if boundary=='auto_silence' else add)('audio_boundary_text',sid,message)
        if form['writing']:
            for k in ['outline','language','model_analysis']:
                if not isinstance(s.get('writing_steps',{}).get(k),list):add('writing_field_type',sid,'writing_steps.'+k+' 必须为数组')
    if answer_key:
        key_path=Path(answer_key)
        if not key_path.is_file():add('answer_key_missing_file','sources','--answer-key 指向的文件不存在')
        else:
            table=json.loads(key_path.read_text(encoding='utf-8'));rows=table.get('answers',table)
            official=0
            for s in secs:
                for q in s.get('questions',[]):
                    if q.get('answer_status')!='official':continue
                    official+=1;qid=str(q['id']);expected=rows.get(qid)
                    given=q.get('answer');given=given if isinstance(given,list) else [given]
                    given=[str(x).strip().upper() for x in given if x not in (None,'')]
                    if expected is None:add('answer_key_entry_missing',qid,f'答案原件解析表里没有第 {qid} 题，无法证明这是官方答案')
                    elif not answer_match(expected,given):add('answer_key_mismatch',qid,f'答案原件解析为 {expected}，成品写 {given}')
            if official:
                fingerprint=str(table.get('answer_source_sha256') or '').strip().lower()
                if not fingerprint:add('answer_key_provenance','sources','答案表缺少原件指纹，重新运行 scripts/answers.py extract')
                else:
                    # 解析表必须来自台账登记的那份答案原件；否则"答案原件 → answers.json"这一环没有被证明。
                    declared={str(x.get('sha256') or '').strip().lower() for x in (ledger or {}).get('sources',[]) if x.get('role')=='answers' and x.get('sha256')}
                    if not declared:add('answer_file_fingerprint_missing','sources','official 答案要求台账里 role=answers 的原始答案文件登记 SHA256')
                    elif fingerprint not in declared:add('answer_key_not_registered','sources','答案表指纹与台账登记的答案原件不一致：answers.json 必须由台账那份答案文件解析而来')
                if table.get('answer_source_kind')=='image_transcription':
                    # 图片版答案只能靠人读图转录，机器无法逐字形核对；如实标出来，不冒充脚本解析。
                    warn('answer_key_image_transcription','sources','答案表来自图片转录（answer_source_kind=image_transcription）：必须逐题与答案原图比对，构建通过不代表答案已被机器核对')
    if audio_report:
        warnings+= [{'code':'audio_wiring_pending','location':item.split('：')[0],'message':item} for item in audio_report['pending']]
    return {'status':'blocked' if issues else 'automated_checks_passed','delivery_status':'not_ready' if issues else 'content_and_browser_review_required','errors':issues,'warnings':warnings,'audio_wiring':audio_report,'source_ledger_sha256':file_digest(ledger_path) if ledger_path.is_file() else None,'scope':'Checks source-ledger consistency and detectable defects. Does not certify that ledger transcription or teaching reasoning is correct. Never generate the ledger from completed lesson data to bypass checks.'}

def main():
    p=argparse.ArgumentParser();p.add_argument('exam');p.add_argument('--source-ledger');p.add_argument('--answer-key');p.add_argument('--audio-bundle');p.add_argument('--report');a=p.parse_args();path=Path(a.exam)
    try:r=audit_exam(json.loads(path.read_text(encoding='utf-8')),path.parent,a.source_ledger,a.answer_key,a.audio_bundle)
    except (OSError,ValueError,KeyError,TypeError) as e:r={'status':'blocked','delivery_status':'not_ready','errors':[{'code':'invalid_audit_input','message':str(e)}]}
    text=json.dumps(r,ensure_ascii=False,indent=2)
    if a.report:Path(a.report).write_text(text,encoding='utf-8')
    print(text);return 1 if r['status']=='blocked' else 0
if __name__=='__main__':force_utf8();raise SystemExit(main())
