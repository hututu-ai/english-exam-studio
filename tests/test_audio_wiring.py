import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import audio_wiring,section_kinds

_OMIT=object()  # 表示"这个字段整个不写"，与写成 null 是两种输入

def make_wav(path,seconds=6.0):
    """真实的小 WAV：wire_audio 只做指纹与路径，不需要 ffmpeg。"""
    import wave
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with wave.open(str(path),'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(b'\x00\x00'*int(seconds*8000))
    return path

class Fixture:
    def __init__(self,root):
        self.root=Path(root);self.src=self.root/'paper';self.src.mkdir(parents=True,exist_ok=True)
        self.bundle=self.src/'audio-work';self.bundle.mkdir(parents=True,exist_ok=True)
        self.full=make_wav(self.bundle/'full.wav',6.0)
        self.full_sha=audio_wiring.sha256(self.full)
    def segments(self,segments,verification_mode='verified',kind='text',full_audio='full.wav',name='segments.json'):
        data={'kind':kind,'source_audio_sha256':self.full_sha,'full_audio':full_audio,'segments':segments}
        if verification_mode is not _OMIT:data['verification_mode']=verification_mode
        (self.bundle/name).write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8');return data
    def transcript(self,same_audio=True,name='transcript.json'):
        payload={'source_audio_sha256':self.full_sha if same_audio else 'f'*64,'duration':6.0,
                 'segments':[{'start':0.0,'end':2.4,'text':'Hello there.'},{'start':2.4,'end':6.0,'text':'Nice to meet you.'}]}
        p=self.bundle/name;p.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8');return p
    def clip(self,name,seconds=2.4):
        return make_wav(self.bundle/name,seconds)
    def exam(self,questions='[{"id":"1","stem":"q"}]'):
        return {'title':'t','sections':[{'id':'L1','kind':'listening','title':'Text 1','questions':json.loads(questions)}]}

class WireAudio(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.f=Fixture(self.tmp.name)
        self.f.clip('L1.mp3')
    def wire(self,d=None,directory=None):
        return audio_wiring.wire_audio(d if d is not None else self.f.exam(),self.f.src,directory if directory is not None else self.f.bundle)

    def test_clip_is_wired_with_relative_path_and_verified_boundary(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True,'opening_quote':'Hello there.','closing_quote':'Nice to meet you.'}])
        tr=self.f.transcript();d=self.f.exam();report=self.wire(d)
        section=d['sections'][0]
        self.assertEqual(section['audio'],'audio-work/L1.mp3')
        self.assertEqual(section['audio_scope'],'text');self.assertEqual(section['audio_duration'],2.4)
        self.assertEqual(section['audio_alignment']['boundary'],'verified')
        self.assertEqual(section['audio_alignment']['mode'],'verified')
        self.assertEqual(section['audio_alignment']['full_start'],0.0)
        self.assertEqual(section['audio_alignment']['transcript_file'],'audio-work/transcript.json')
        self.assertEqual(section['audio_alignment']['transcript_sha256'],audio_wiring.sha256(tr))
        self.assertEqual(d['full_audio'],'audio-work/full.wav')
        self.assertEqual(report['pending'],[]);self.assertEqual(report['mode'],'verified')
        self.assertEqual(report['sections'][0]['mode'],'text_clip')
    def test_unverified_segment_is_marked_and_pending(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':False}],verification_mode='auto_silence')
        d=self.f.exam();report=self.wire(d)
        self.assertEqual(d['sections'][0]['audio_alignment']['boundary'],'auto_silence')
        self.assertTrue(any('静音自动分段' in x for x in report['pending']))
        self.assertTrue(any('qa-report' in x for x in report['pending']))
    def test_missing_verification_mode_is_not_replaced_by_verified(self):
        """清单整个不写 mode 时不许凭空补 verified——页面靠它判断是否标「边界待核对」。"""
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}],verification_mode=_OMIT)
        d=self.f.exam();report=self.wire(d)
        alignment=d['sections'][0]['audio_alignment']
        self.assertNotIn('mode',alignment)
        self.assertEqual(alignment['boundary'],'verified')
        self.assertTrue(any('verification_mode' in x for x in report['pending']))
    def test_transcript_from_another_recording_is_never_attached(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}])
        self.f.transcript(same_audio=False)
        d=self.f.exam();report=self.wire(d)
        self.assertNotIn('transcript_file',d['sections'][0]['audio_alignment'])
        self.assertTrue(any('source_audio_sha256 不匹配' in x for x in report['pending']),report['pending'])
    def test_missing_full_audio_does_not_guess_a_transcript(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}],full_audio='gone.wav')
        self.f.transcript()
        d=self.f.exam();report=self.wire(d)
        self.assertNotIn('transcript_file',d['sections'][0]['audio_alignment'])
        self.assertNotIn('full_audio',d)
        self.assertTrue(any('整卷原音不在磁盘上' in x for x in report['pending']),report['pending'])
    def test_transcript_without_source_hash_is_not_attached_when_audio_is_missing(self):
        """没有 source_audio_sha256 的转写最容易误命中：算不出指纹时 None==None 会把它当同源，必须拒绝。"""
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}],full_audio='gone.wav')
        (self.f.bundle/'transcript.json').write_text(json.dumps({'segments':[{'start':0,'end':1,'text':'x'}]}),encoding='utf-8')
        d=self.f.exam();report=self.wire(d)
        self.assertNotIn('transcript_file',d['sections'][0]['audio_alignment'])
        self.assertTrue(any('整卷原音不在磁盘上' in x for x in report['pending']),report['pending'])
    def test_already_wired_sections_are_left_alone(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}])
        d=self.f.exam();d['sections'][0]['audio']='teacher/mine.mp3'
        report=self.wire(d)
        self.assertEqual(d['sections'][0]['audio'],'teacher/mine.mp3')
        self.assertEqual(report['sections'],[],'已接好音频的节不再改写，quality_gate 也不会重复注入')
    def test_full_paper_fallback_names_the_reason(self):
        self.f.segments([{'id':'L9','audio':'L9.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}])
        d=self.f.exam();d['sections'].append({'id':'L2','kind':'listening','title':'Text 2','questions':[{'id':'2','stem':'q2'}]})
        report=self.wire(d)
        section=d['sections'][0]
        self.assertEqual(section['audio'],'audio-work/full.wav');self.assertEqual(section['audio_scope'],'full_paper')
        self.assertEqual(section['audio_alignment'],{'mode':'unsegmented','boundary':'not_split'})
        self.assertTrue(any('未分段' in x for x in report['pending']))
        self.assertEqual([x['mode'] for x in report['sections']],['full_paper','full_paper'])
    def test_single_listening_section_falls_back_to_the_only_segment(self):
        self.f.segments([{'id':'TEXT-A','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}])
        d=self.f.exam();report=self.wire(d)
        self.assertEqual(d['sections'][0]['audio'],'audio-work/L1.mp3')
        self.assertEqual(report['sections'][0]['mode'],'text_clip')
    def test_question_clips_get_context_relative_to_the_text_clip(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':1.0,'end':3.4,'verified':True}])
        qdir=self.f.bundle/'questions';qdir.mkdir(exist_ok=True);make_wav(qdir/'Q1.mp3',1.2)
        (qdir/'segments.json').write_text(json.dumps({'kind':'question','full_audio':'full.wav','source_audio_sha256':self.f.full_sha,
            'verification_mode':'verified','segments':[{'id':'Q1','audio':'Q1.mp3','duration':1.2,'start':2.0,'end':3.2,'verified':True,
            'question_ids':['1'],'evidence':'第1题所需语境'}]},ensure_ascii=False),encoding='utf-8')
        d=self.f.exam();report=self.wire(d)
        q=d['sections'][0]['questions'][0]
        self.assertEqual(q['audio'],'audio-work/questions/Q1.mp3');self.assertEqual(q['audio_duration'],1.2)
        self.assertEqual(q['audio_context']['text_id'],'L1')
        self.assertEqual(q['audio_context']['start'],1.0,'题目切片要换成本文段内的相对时间')
        self.assertEqual(q['audio_context']['end'],2.2)
        self.assertEqual(q['audio_context']['selection_reason'],'第1题所需语境')
        self.assertEqual(report['questions_with_clip'],1)
    def test_question_clip_without_text_bundle_starts_at_zero(self):
        """只有逐题切片、没有整段清单时，题目时间要相对切片自身（不是 30s 处的绝对时间）。"""
        solo=self.f.src/'audio-q';qdir=solo/'questions';qdir.mkdir(parents=True)
        make_wav(qdir/'Q1.mp3',1.0)
        (qdir/'segments.json').write_text(json.dumps({'kind':'question','segments':[{'id':'Q1','audio':'Q1.mp3','duration':1.0,
            'start':30.0,'end':31.0,'question_ids':['1']}]},ensure_ascii=False),encoding='utf-8')
        d=self.f.exam();audio_wiring.wire_audio(d,self.f.src,solo)
        q=d['sections'][0]['questions'][0]
        self.assertEqual(q['audio_context']['start'],0.0);self.assertEqual(q['audio_context']['end'],1.0)
        self.assertEqual(q['audio_context']['selection_reason'],'按题意保留本题所需完整语境')
        self.assertEqual(q['audio'],'audio-q/questions/Q1.mp3')
    def test_non_listening_sections_are_not_touched(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':2.4,'start':0.0,'end':2.4,'verified':True}])
        d=self.f.exam();d['sections'].append({'id':'R1','kind':'reading','title':'阅读','questions':[{'id':'2','stem':'r'}]})
        self.wire(d)
        self.assertNotIn('audio',d['sections'][1])
    def test_rel_handles_a_different_drive_like_windows(self):
        with patch.object(audio_wiring.os.path,'relpath',side_effect=ValueError('different drives')):
            result=audio_wiring.rel('D:/audio/L1.mp3','C:/paper')
        self.assertTrue(result.endswith('D:/audio/L1.mp3'),result)
        self.assertNotIn('\\\\',result,'跨盘时应给绝对路径且统一成正斜杠')
        self.assertEqual(audio_wiring.rel('/a/b/L1.mp3','/a'),'b/L1.mp3')
    def test_bundle_dir_prefers_explicit_and_refuses_missing(self):
        self.assertEqual(audio_wiring.bundle_dir(self.f.src,str(self.f.bundle)),self.f.bundle.resolve())
        with self.assertRaisesRegex(AssertionError,'音频目录不存在'):audio_wiring.bundle_dir(self.f.src,str(self.f.src/'nope'))
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':1.0,'start':0,'end':1,'verified':True}])
        self.assertEqual(audio_wiring.bundle_dir(self.f.src),self.f.bundle,'未指定时按 audio-work/audio-out 等约定自动识别')
    def test_wrong_segment_kind_is_refused(self):
        self.f.segments([{'id':'L1','audio':'L1.mp3','duration':1.0,'start':0,'end':1,'verified':True}],kind='question')
        with self.assertRaisesRegex(AssertionError,'不是 text 类型的切段清单'):self.wire()
    def test_quality_gate_flags_a_missing_boundary(self):
        """页面只在 auto_silence/未分段时标「边界待核对」，所以 boundary 必须写明。"""
        import quality_gate
        d={'sections':[{'id':'L1','kind':'listening','audio':'L1.mp3','audio_duration':2.4,
                        'audio_alignment':{'mode':'text','full_start':0.0,'full_end':2.4}}]}
        report=quality_gate.audit_exam(d,self.f.src)
        codes=[e['code'] for e in report['errors']]
        self.assertIn('audio_alignment_boundary_missing',codes,report['errors'])
        self.assertTrue(any('boundary' in e['message'] for e in report['errors']))
    def test_quality_gate_does_not_require_boundary_for_unsegmented(self):
        import quality_gate
        d={'sections':[{'id':'L1','kind':'listening','audio':'full.wav','audio_duration':6.0,
                        'audio_alignment':{'mode':'unsegmented','boundary':'not_split'}}]}
        report=quality_gate.audit_exam(d,self.f.src)
        self.assertNotIn('audio_alignment_boundary_missing',[e['code'] for e in report['errors']])

class RealBundleBinding(unittest.TestCase):
    """Run a real cut once for each recording, then isolate the files each test changes."""
    @classmethod
    def setUpClass(cls):
        import contextlib, io, math, struct, wave
        from types import SimpleNamespace
        from audio import cut
        from platform_tools import find_tool
        if not all(find_tool(tool) for tool in ('ffmpeg','ffprobe')):
            raise unittest.SkipTest('需要 FFmpeg 和 ffprobe')
        workspace=tempfile.TemporaryDirectory(prefix='听力绑定原件 ')
        cls.addClassCleanup(workspace.cleanup)
        cls.materials=Path(workspace.name).resolve()
        for name,hz in [('第一份 录音',440),('第二份 录音',880)]:
            source=cls.materials/(name+'.wav')
            bundle=cls.materials/name
            samples=b''.join(struct.pack('<h',round(11000*math.sin(2*math.pi*hz*i/8000))) for i in range(48000))
            with wave.open(str(source),'wb') as recording:
                recording.setparams((1,2,8000,0,'NONE',''))
                recording.writeframes(samples)
            for kind,destination,sid,start,end in [('text',bundle,'TEXT-A',2,5),('question',bundle/'questions','Q1',3,4)]:
                row={'id':sid,'question_ids':['1'],'start':start,'end':end,'verified':True,'evidence':'已核对本题所需的完整语境'}
                path=cls.materials/(name+kind+'.json')
                path.write_text(json.dumps({'kind':kind,'expected_count':1,'segments':[row]}),encoding='utf-8')
                with contextlib.redirect_stderr(io.StringIO()):
                    cut(SimpleNamespace(input=str(source),out=str(destination),manifest=str(path),transcript=None,
                                        resume=False,allow_unverified=False,threads=2,jobs=1))

    def setUp(self):
        import shutil
        temp=tempfile.TemporaryDirectory(prefix='双语 路径 ')
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        shutil.copytree(self.materials,self.root,dirs_exist_ok=True)
        self.first=self.root/'第一份 录音';self.second=self.root/'第二份 录音'
        self.original=self.first.with_suffix('.wav');self.updated=self.second.with_suffix('.wav')
        self.doc={'sections':[{'id':'L1','kind':'listening','questions':[{'id':'1'}]}]}
        self.section=self.doc['sections'][0];self.q=self.section['questions'][0]

    def wire(self,bundle):
        audio_wiring.wire_audio(self.doc,self.root,bundle)

    def test_alias_and_rebinding_update_all_three_players(self):
        from copy import deepcopy
        from listening_delivery import check
        from quality_gate import audit_exam
        self.wire(self.first)
        self.assertEqual((self.q['audio_context']['start'],self.q['audio_context']['end']),(1,2))
        self.assertNotEqual(audio_wiring.sha256(self.first/'questions/Q1.mp3'),audio_wiring.sha256(self.second/'questions/Q1.mp3'))
        plan={'materials':[{'role':'audio','sha256':audio_wiring.sha256(self.original)}]}
        self.assertEqual(check(self.doc,plan,self.root)['status'],'segmented')
        ledger=self.root/'ledger.json'
        ledger.write_text(json.dumps({'sources':[dict(plan['materials'][0],path=self.original.name)],'sections':[]}),encoding='utf-8')
        audited=deepcopy(self.doc)
        report=audit_exam(audited,self.root,ledger_path=ledger,audio_bundle=self.second)
        self.assertEqual((self.root/audited['full_audio']).resolve(),self.second/'full.wav')
        self.assertIn('audio_source_not_registered',[error['code'] for error in report['errors']])
        self.wire(self.second)
        self.assertEqual((self.root/self.doc['full_audio']).resolve(),self.second/'full.wav')
        self.assertEqual((self.root/self.section['audio']).resolve(),self.second/'TEXT-A.mp3')
        self.assertEqual((self.root/self.q['audio']).resolve(),self.second/'questions/Q1.mp3')
        with self.assertRaisesRegex(ValueError,'课件整卷原音与本次教师计划登记的录音指纹不符'):
            check(self.doc,plan,self.root)
        plan['materials'][0]['sha256']=audio_wiring.sha256(self.updated)
        self.assertEqual(check(self.doc,plan,self.root)['status'],'segmented')
        (self.second/'questions/segments.json').unlink()
        self.wire(self.second)
        self.assertNotIn('audio',self.q)

    def test_discovery_matches_current_plan_and_quality_ledger(self):
        import shutil
        from quality_gate import audit_exam
        stale=self.root/'audio-work';current=self.root/'audio-out'
        shutil.copytree(self.first,stale);shutil.copytree(self.second,current)
        fingerprint=audio_wiring.sha256(self.updated)
        registered={'role':'audio','sha256':fingerprint,'path':self.updated.name}
        plan={'materials':[registered,{'role':'paper','sha256':'0'*64}]}
        hashes=audio_wiring.audio_material_hashes(plan)
        self.assertEqual(hashes,{fingerprint})
        self.assertEqual(audio_wiring.audio_material_hashes(None),set())
        self.assertEqual(audio_wiring.bundle_dir(self.root),stale)
        self.assertEqual(audio_wiring.bundle_dir(self.root,source_hashes=hashes),current)
        self.assertEqual(audio_wiring.bundle_dir(self.root,stale,hashes),stale)
        self.assertIsNone(audio_wiring.bundle_dir(self.root,source_hashes={'0'*64}))
        ledger=self.root/'source-ledger.json'
        ledger.write_text(json.dumps({'sources':[registered],'sections':[]}),encoding='utf-8')
        self.wire(self.first)  # the stored binding also came from last year's automatic build
        report=audit_exam(self.doc,self.root)
        self.assertEqual(Path(report['audio_wiring']['bundle']),current)
        self.assertEqual((self.root/self.q['audio']).resolve(),current/'questions/Q1.mp3')
        # Older manifests can prove provenance using an unconverted full copy on disk.
        manifest=current/'segments.json';legacy=json.loads(manifest.read_bytes())
        legacy.pop('source_audio_sha256')
        manifest.write_text(json.dumps(legacy),encoding='utf-8')
        self.assertEqual(audio_wiring.bundle_dir(self.root,source_hashes=hashes),current)
        shutil.copyfile(self.original,current/'full.wav')
        self.assertIsNone(audio_wiring.bundle_dir(self.root,source_hashes=hashes))
        # A manually bound, current recording remains usable when no auto bundle matches.
        self.doc['full_audio']=self.updated.name
        self.section['audio']=str(self.second/'TEXT-A.mp3')
        self.q['audio']=str(self.second/'questions/Q1.mp3')
        self.assertIsNone(audit_exam(self.doc,self.root)['audio_wiring'])
        self.assertEqual(self.section['audio'],str(self.second/'TEXT-A.mp3'))

    def test_relocated_same_recording_uses_the_new_bundle_paths(self):
        import shutil
        moved=self.root/'移动 后'
        self.wire(self.first)
        shutil.copytree(self.first,moved)
        self.wire(moved)
        shutil.rmtree(self.first)
        self.assertTrue(all((self.root/name).is_file() for name in
                            (self.doc['full_audio'],self.section['audio'],self.q['audio'])))

    def test_converted_cut_keeps_the_exact_original_for_transcript_binding(self):
        import contextlib, io, subprocess
        from types import SimpleNamespace
        from audio import cut
        from platform_tools import ffmpeg_bin
        source=self.root/'非浏览器 原音.aiff'
        subprocess.run([ffmpeg_bin(),'-v','error','-i',str(self.original),str(source)],check=True)
        bundle=self.root/'已转码'
        row={'id':'L1','question_ids':['1'],'start':2,'end':5,'verified':True,'evidence':'题组依据'}
        manifest=self.root/'时间窗.json'
        manifest.write_text(json.dumps({'kind':'text','expected_count':1,'segments':[row]}),encoding='utf-8')
        with contextlib.redirect_stderr(io.StringIO()):
            cut(SimpleNamespace(input=str(source),out=str(bundle),manifest=str(manifest),transcript=None,
                                resume=False,allow_unverified=False,threads=2,jobs=1))
        fingerprint=audio_wiring.sha256(source)
        self.assertNotEqual(audio_wiring.sha256(bundle/'full.mp3'),fingerprint)
        (bundle/'transcript.json').write_text(json.dumps({'source_audio_sha256':fingerprint}),encoding='utf-8')
        self.wire(bundle)
        self.assertEqual((self.root/self.doc['full_audio']).resolve(),source)
        self.assertEqual((self.root/self.section['audio_alignment']['transcript_file']).resolve(),bundle/'transcript.json')

    def test_mixed_recordings_are_rejected(self):
        import shutil
        self.doc['full_audio']=self.original.name
        with self.assertRaisesRegex(ValueError,'题稿指定的整卷录音与切片清单不一致'):
            self.wire(self.second)
        self.doc.pop('full_audio')
        shutil.copytree(self.first/'questions',self.second/'questions',dirs_exist_ok=True)
        with self.assertRaisesRegex(ValueError,'题组与逐题切片来自不同原音'):
            self.wire(self.second)
        reading={'sections':[{'id':'R','kind':'reading','questions':[]}]}
        audio_wiring.wire_audio(reading,self.root,self.second)
        self.assertNotIn('full_audio',reading)
        manifest=self.second/'segments.json'
        saved=manifest.read_bytes();manifest.unlink()
        self.doc['full_audio']=self.updated.name
        with self.assertRaisesRegex(ValueError,'逐题清单与题稿的整卷原音指纹不符'):
            self.wire(self.second)
        manifest.write_bytes(saved)
        (self.second/'questions/segments.json').unlink()
        shutil.copyfile(self.original,self.second/'full.wav')
        with self.assertRaisesRegex(ValueError,'题组清单与当前整卷原音指纹不符'):
            self.wire(self.second)

    def test_ambiguous_question_mapping_and_out_of_window_are_rejected(self):
        from copy import deepcopy
        groups=self.second/'segments.json';questions=self.second/'questions/segments.json'
        def rejects(manifest,rows,error):
            data=json.loads(manifest.read_bytes())
            manifest.write_text(json.dumps(dict(data,segments=rows)),encoding='utf-8')
            try:
                with self.assertRaisesRegex(ValueError,error):
                    audio_wiring.wire_audio(deepcopy(self.doc),self.root,self.second)
            finally:manifest.write_text(json.dumps(data),encoding='utf-8')
        group=json.loads(groups.read_bytes())['segments'][0]
        question=json.loads(questions.read_bytes())['segments'][0]
        rejects(groups,[dict(group,question_ids=['9'])],'题号与切片清单的题组不一致')
        rejects(groups,[group,dict(group,id='EXTRA')],'题号跨越多个切片清单题组')
        rejects(questions,[dict(question,start=1,end=2)],'题的原音时间窗超出所属题组')
        rejects(questions,[dict(question,group_id='WRONG')],'题的切片所属题组与题稿不一致')
        rejects(questions,[question,dict(question,id='renamed')],'题对应多份逐题切片')

if __name__=='__main__':unittest.main()
