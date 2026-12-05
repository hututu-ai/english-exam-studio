"""Delivery contract: playable full recording is not segmented listening.

Supports graceful partial delivery (mode='partial' or allow_partial=True) so 1-2
hard-to-isolate questions fall back to their segmented group player with a clear
note instead of blocking the entire exam.
"""
from pathlib import Path
from audio_wiring import audio_material_hashes, sha256
from section_kinds import is_listening
from listening_boundaries import inspect as inspect_boundaries, machine_claim

def check(document,plan,base):
    groups=[s for s in document.get('sections',[]) if is_listening(s)]
    if not groups:return {'status':'not_applicable'}
    choice=plan.get('listening_delivery') or {}
    mode=choice.get('mode','questions')
    allow_partial=bool(choice.get('allow_partial')) or mode=='partial'
    if mode not in ('questions','partial','groups','full_recording'):raise ValueError('听力交付模式无效')
    if mode in ('groups','full_recording'):
        if choice.get('confirmed') is not True or not str(choice.get('teacher_response','')).strip():raise ValueError('降低听力分段要求须记录老师本次明确同意，不能由 Agent 默认降级')
        if plan.get('mode')=='intensive':raise ValueError('精听任务不能降级为整卷录音或仅题组，请完成逐题语境分段')
    recorded=audio_material_hashes(plan)
    if recorded:
        full=Path(base)/(document.get('full_audio_source') or document.get('full_audio') or '')
        if not full.is_file() or sha256(full) not in recorded:
            raise ValueError('课件整卷原音与本次教师计划登记的录音指纹不符，请选择本次原音重新切分')
    if mode=='full_recording':return {'status':'teacher_approved_full_recording','mode':mode,'note':'未分段，不是完整精听'}
    candidates=[s for s in groups if machine_claim(s) or (s.get('audio_alignment') or {}).get('boundary')=='auto_silence']
    checked=inspect_boundaries({**document,'sections':candidates},base,confined=False)
    by_id={row['section_id']:row for row in checked['sections']}
    errors=[];group_files=[];n=0;fallback_questions=[]
    def resolve(name):return (Path(base)/name).resolve() if name else None
    for s in groups:
        align=s.get('audio_alignment') or {};file=resolve(s.get('audio'))
        result=by_id.get(str(s['id']),{})
        if s.get('audio_scope')!='text' or align.get('mode')=='unsegmented' or (not allow_partial and (machine_claim(s) or align.get('boundary')!='verified') and result.get('status')!='machine_checked'):
            errors.append(s['id']+'：'+result.get('reason','题组未分段或边界未核对'))
        if not file or not file.is_file():errors.append(s['id']+'：缺少实际题组音频')
        else:group_files.append((s['id'],sha256(file)))
        if mode in ('questions','partial'):
            for q in s.get('questions',[]):
                clip=resolve(q.get('audio'));context=q.get('audio_context') or {}
                if not clip or not clip.is_file() or not context.get('selection_reason'):
                    if allow_partial:
                        fallback_questions.append(str(q['id']))
                    else:
                        errors.append('第 '+str(q['id'])+' 题：缺少逐题语境音频或选段依据')
                else:n+=1
    if len(group_files)>1 and len({h for _,h in group_files})<len(group_files):errors.append('多个题组使用了相同录音内容，不能复制整卷原音冒充分段')
    if errors:raise ValueError('听力分段尚未完成，不能交付为精听成品：\n'+'\n'.join(errors)+'\n请完成 listening_pipeline.py run → cut（个别难题可加 --allow-partial 保留题组与其余逐题切片），并通过 --audio-bundle 接入题组与逐题切片；缺环境请先按授权准备 faster-whisper / WhisperX。')
    if fallback_questions:
        return {'status':'partial_segmented','mode':'partial','groups':len(groups),'question_clips':n,'fallback_questions':fallback_questions,
                'note':'其余题组与逐题切片已完成；个别未切出的小题已回退到所属题组播放器并标注待核'}
    return {'status':'segmented','mode':mode,'groups':len(groups),'question_clips':n}
