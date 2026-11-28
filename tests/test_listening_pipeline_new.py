import json,subprocess,sys,tempfile,unittest,wave
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import listening_pipeline as lp,speech_runtime
from audio_wiring import wire_audio
from platform_tools import find_tool

class ListeningPipeline(unittest.TestCase):
    def test_intro_and_second_repeat_are_excluded(self):
        text='I bought a football in that new department store. It cost fifteen pounds.'
        exam={'sections':[{'id':'L1','kind':'listening','paragraphs':[{'id':'p','text':text}],'questions':[{'id':'1'}]}]}
        rows=[{'start':0,'end':15,'text':'现在听下面第一段录音'}, {'start':20,'end':30,'text':text},{'start':32,'end':42,'text':text}]
        r=lp.group_windows(exam,{'segments':rows},50);self.assertFalse(r['issues']);self.assertAlmostEqual(r['segments'][0]['start'],19.7);self.assertFalse(r['segments'][0]['verified'])
    def test_no_text_does_not_invent_windows(self):
        r=lp.group_windows({'sections':[{'id':'L1','kind':'listening','paragraphs':[]}]},{'segments':[]},40);self.assertTrue(r['issues']);self.assertFalse(r['segments'])
    def test_adjacent_asr_segments_do_not_lose_second_group(self):
        texts=['We should leave before eight.', 'The train arrives after nine.']
        exam={'sections':[{'id':f'L{i+1}','kind':'listening','paragraphs':[{'text':text}]} for i,text in enumerate(texts)]}
        rows=[{'start':i+1,'end':i+2,'text':text} for i,text in enumerate(texts)]
        windows=lp.group_windows(exam,{'segments':rows},4)
        self.assertFalse(windows['issues'])
        first,second=windows['segments']
        self.assertEqual(second['start'],2)
        self.assertEqual(first['end'],second['start'])
    def test_no_matching_text_stops(self):
        r=lp.group_windows({'sections':[{'id':'L1','kind':'listening','paragraphs':[{'text':'Something completely different.'}]}]},{'segments':[{'start':1,'end':4,'text':'Nothing matches today'}]},5);self.assertTrue(r['issues'])
    def test_question_preserves_whole_sentence_and_pending(self):
        words=[{'word':t,'start':i,'end':i+.5} for i,t in enumerate(['We','should','not','leave','until','nine.'])]
        exam={'sections':[{'id':'L1','questions':[{'id':'1','evidence':[{'quote':'until nine'}]}]}]}
        r=lp.question_contexts(exam,{'segments':[{'id':'L1','start':0,'end':6,'words':words}]})
        self.assertFalse(r['issues']);self.assertEqual(r['segments'][0]['context'],'We should not leave until nine.');self.assertFalse(r['segments'][0]['verified'])
    def test_ambiguous_evidence_stops(self):
        words=[{'word':w,'start':i,'end':i+.2} for i,w in enumerate(['nine','nine'])]
        r=lp.question_contexts({'sections':[{'id':'L1','questions':[{'id':'1','evidence':[{'quote':'nine'}]}]}]},{'segments':[{'id':'L1','start':0,'end':3,'words':words}]});self.assertTrue(r['issues'])
    def test_existing_timed_text_skips_runtime(self):
        with patch.object(speech_runtime,'probe',side_effect=AssertionError('must not probe')):
            self.assertEqual(speech_runtime.choose(timed_transcript=True)['backend'],'timed_transcript')
    def test_install_needs_authorization(self):
        with tempfile.TemporaryDirectory() as t,patch.object(speech_runtime,'probe',return_value={'status':'needs_setup'}),patch.object(speech_runtime,'run',side_effect=AssertionError('must not install')):
            self.assertEqual(speech_runtime.prepare(Path(t)/'venv')['status'],'awaiting_install_approval')
    def test_venv_executable_not_resolved_out_of_environment(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'python';p.write_text('fixture')
            with patch.object(Path,'resolve',side_effect=AssertionError('must not resolve venv symlinks')):
                self.assertIn(str(p),speech_runtime.candidates(str(p)))

    @unittest.skipUnless(find_tool('ffmpeg') and find_tool('ffprobe'),'需要 FFmpeg 和 ffprobe')
    def test_cut_cli_preserves_wav_provenance_and_resumes_with_in_place_transcript(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            audio=root/'测试录音.wav'
            with wave.open(str(audio),'wb') as recording:
                recording.setparams((1,2,16000,0,'NONE',''))
                recording.writeframes(b'\0\0'*48000)
            source=lp.sha256(audio)
            output=root/'output';output.mkdir()
            transcript=output/'transcript.json'
            lp.save(transcript,{'source_audio_sha256':source,'segments':[{'start':0,'end':2.5,'text':'The train arrives after nine.'}]})
            reviewed={'question_ids':['1'],'verified':True,'evidence':'合成测试材料的预先设定时间与范围'}
            manifest=root/'cuts.json'
            lp.save(manifest,{'source_audio_sha256':source,'expected_group_ids':['L1'],'expected_question_ids':['1'],
                              'segments':[{**reviewed,'id':'L1','start':0,'end':2.5,'opening_quote':'The train arrives after nine','closing_quote':'The train arrives after nine'},
                                          {**reviewed,'id':'Q1','group_id':'L1','start':.5,'end':1.7}]})
            command=[sys.executable,str(ROOT/'scripts/listening_pipeline.py'),'cut','--audio',str(audio),
                     '--manifest',str(manifest),'--transcript',str(transcript),'--out',str(output)]
            def invoke():
                result=subprocess.run(command,capture_output=True,text=True,encoding='utf-8',timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                return json.loads(result.stdout)
            self.assertEqual(invoke()['status'],'cuts_verified_by_record')
            self.assertEqual(lp.sha256(output/'full.wav'),source)
            exam={'sections':[{'id':'L1','kind':'listening','questions':[{'id':'1'}]}]}
            report=wire_audio(exam,root,output)
            self.assertEqual(report['pending'],[])
            self.assertEqual(report['questions_with_clip'],1)
            self.assertEqual(exam['sections'][0]['audio_alignment']['transcript_file'],'output/transcript.json')
            resumed=invoke()['cuts']
            self.assertEqual(resumed['text']['reused'],['L1'])
            self.assertEqual(resumed['question']['reused'],['Q1'])


class AutomaticListeningCuts(unittest.TestCase):
    def setUp(self):
        from preferences import DEFAULTS
        from task_contract import material_records
        from types import SimpleNamespace
        import math, struct
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.wav=self.base/'original.wav'
        with wave.open(str(self.wav),'wb') as recording:
            recording.setparams((1,2,8000,0,'NONE',''))
            signal=[int(7000*math.sin((210+i//4000*17)*2*math.pi*i/8000)) for i in range(32000)]
            recording.writeframes(struct.pack('<'+'h'*len(signal),*signal))
        self.source=lp.sha256(self.wav)
        self.exam=self.base/'exam.json'
        question=lambda n,quote:{'id':str(n),'evidence':[{'paragraph_id':'L1-p','quote':quote}]}
        self.lines=['I bought a ticket.', 'The train leaves early.']
        self.section={'id':'L1','kind':'listening','paragraphs':[{'id':'L1-p','text':' '.join(self.lines)}],
                      'questions':[question(1,'bought a ticket'),question(2,'train leaves early')]}
        lp.save(self.exam,{'sections':[self.section]})
        rows=[]
        for idx,line in enumerate(self.lines):
            start=.5+1.5*idx
            words=[{'word':word,'start':start+k*.25,'end':start+k*.25+.2} for k,word in enumerate(line.split())]
            rows.append({'start':start,'end':start+1,'text':line,'words':words})
        self.raw={'source_audio_sha256':self.source,'segments':rows}
        self.transcript=self.base/'input-transcript.json'
        lp.save(self.transcript,self.raw)
        self.ledger=self.base/'ledger.json';lp.save(self.ledger,{})
        self.plan=self.base/'plan.json'
        lp.save(self.plan,{'confirmed':True,'task_id':'synthetic','teacher_response':'自动裁剪回归测试选择听力',
                           'mode':'intensive','sections':'listening','features':{k:False for k in DEFAULTS},
                           'materials':material_records(['audio='+str(self.wav)])})
        self.work=self.base/'work'
        self.args=SimpleNamespace(audio=self.wav,exam=self.exam,out=self.work,transcript=self.transcript,plan=self.plan,
                                  windows=None,python=None,cache=self.base/'cache',seconds=5)
        self.manifest=self.work/'cuts-candidates.json'
        self.bundle=self.base/'audio'
        self.cut=SimpleNamespace(audio=self.wav,manifest=self.manifest,out=self.bundle,transcript=None)

    def test_missing_and_ambiguous_evidence_stops_before_cut(self):
        for quote,reason in [('I','唯一'),('not in original','段落')]:
            with self.subTest(quote=quote):
                if quote=='I':
                    self.lines[1]='I leave early.'
                    self.section['paragraphs'][0]['text']=' '.join(self.lines)
                    row=self.raw['segments'][1];row['text']=self.lines[1]
                    row['words']=[{**w,'word':v} for w,v in zip(row['words'],self.lines[1].split())]
                self.section['questions'][0]['evidence'][0]['quote']=quote
                lp.save(self.exam,{'sections':[self.section]});lp.save(self.transcript,self.raw)
                log=lp.execute(self.args)
                self.assertEqual(log['stages'][-1]['status'],'needs_review')
                with self.assertRaisesRegex(ValueError,reason):lp.finalize(self.cut)
                self.assertFalse(self.bundle.exists())

    def test_forged_candidate_and_stale_inputs_are_rechecked(self):
        lp.execute(self.args)
        clean_manifest=lp.read_data(self.manifest)
        altered=lp.read_data(self.manifest)
        altered['segments'][-1].update(start=0,verified=True)
        lp.save(self.manifest,altered)
        with self.assertRaisesRegex(ValueError,'候选清单的题号、引文或边界与重新计算的结果不一致'):lp.finalize(self.cut)
        lp.save(self.manifest,clean_manifest)
        for source in (self.exam,self.transcript,self.work/'transcript.json',self.work/'aligned.json',self.plan):
            with self.subTest(source=source.name):
                original=source.read_bytes();source.write_bytes(original+b' ')
                with self.assertRaisesRegex(ValueError,'缺失或已更改，请用当前试题与原音重新运行 run'):lp.finalize(self.cut)
                source.write_bytes(original)
        self.assertFalse(self.bundle.exists())

    def test_partial_results_retain_passing_rows_and_identify_all_missing_questions(self):
        from copy import deepcopy
        other=deepcopy(self.section);other['id']='L2'
        other['paragraphs']=[{'id':'L2-p','text':'Come here now.'}]
        other['questions']=[{'id':'3','evidence':[]},{'id':'4','evidence':[{'quote':'no matching words'}]}]
        words=[{'word':w,'start':3.4+i*.16,'end':3.5+i*.16} for i,w in enumerate('Come here now.'.split())]
        self.raw['segments'].append({'start':3.4,'end':3.9,'text':'Come here now.','words':words})
        lp.save(self.exam,{'sections':[self.section,other]});lp.save(self.transcript,self.raw)
        phase=lp.execute(self.args)['stages'][-1]
        self.assertEqual(phase['checked_group_ids'],['L1','L2'])
        self.assertEqual(phase['checked_question_ids'],['1','2'])
        self.assertIn('第 3 题',phase['issues'][0]);self.assertIn('第 4 题',phase['issues'][1])
        self.assertEqual(lp.read_data(self.manifest)['expected_question_ids'],['1','2','3','4'])
        with self.assertRaisesRegex(ValueError,'待修复的听力证据：第 3 题.*第 4 题'):lp.finalize(self.cut)
        self.assertFalse(self.bundle.exists())

    def test_nonmonotonic_word_clock_or_forced_alignment_cannot_certify(self):
        log=lp.execute(self.args)
        self.assertEqual(log['stages'][-1]['status'],'machine_checked')
        aligned=lp.read_data(self.work/'aligned.json')
        aligned['segments'][0]['words'][1]['start']=.51
        with self.assertRaisesRegex(ValueError,'有缺失、重叠或超窗的逐词时间'):lp.checked_rows({'sections':[self.section]},self.raw,aligned,self.source,4)
        self.raw['segments'][0]['alignment_text']=self.lines[0]
        with self.assertRaisesRegex(ValueError,'独立转写'):lp.checked_rows({'sections':[self.section]},self.raw,aligned,self.source,4)

    def test_misaligned_group_text_and_timestamps_report_the_specific_problem(self):
        from copy import deepcopy
        lp.execute(self.args)
        reference=lp.read_data(self.work/'aligned.json')['segments'][0]
        cases=[
            ('outside','时间窗超出本次原音范围'),
            ('wrong_text','对齐词与完整题组原文不一致'),
            ('wrong_row','对齐时间与原音转写'),
            ('truncated_start','完整逐词时间未获同源转写支持')]
        for case,reason in cases:
            with self.subTest(case=case):
                group=deepcopy(reference)
                if case=='outside':
                    group['end']=4.1
                elif case=='wrong_text':
                    group['words'][2]['word']='two'
                elif case=='wrong_row':
                    # Move the final word of row one into the pause before the next row.
                    group['words'][3].update(start=1.55,end=1.65)
                else:
                    # All words lie inside the ASR row, but the first 650 ms of speech is missing.
                    for index,word in enumerate(group['words'][:4]):
                        word.update(start=1.15+index*.075,end=1.20+index*.075)
                with self.assertRaisesRegex(ValueError,reason):
                    lp.check_aligned_group(self.section,group,self.raw['segments'],4)

    def test_overlapping_groups_keep_the_first_and_identify_the_second(self):
        from copy import deepcopy
        lp.execute(self.args)
        aligned=lp.read_data(self.work/'aligned.json')
        second=deepcopy(self.section);second['id']='L2';second['questions'][0]['id']='3';second['questions'][1]['id']='4'
        aligned['segments'].append({**aligned['segments'][0],'id':'L2'})
        rows,issues=lp.assess_rows({'sections':[self.section,second]},self.raw,aligned,self.source,4)
        self.assertEqual([r['id'] for r in rows],['L1','Q1','Q2'])
        self.assertEqual(issues,['L2（题号 3, 4）：时间窗与上一题组重叠'])

    def test_low_level_cut_cannot_accept_a_machine_flag_alone(self):
        from audio import cut
        from types import SimpleNamespace
        lp.execute(self.args)
        group=lp.read_data(self.manifest)['segments'][0]
        m=self.base/'subset.json';lp.save(m,{'kind':'text','segments':[group],'expected_count':1})
        args=SimpleNamespace(manifest=str(m))
        with self.assertRaisesRegex(ValueError,'机器核验必须通过 listening_pipeline.py cut'):
            cut(args)
        with self.assertRaisesRegex(ValueError,'切片清单与刚复算的机器证据不符'):
            cut(args,checked_rows=[{**group,'start':.59}])

    @unittest.skipUnless(find_tool('ffmpeg') and find_tool('ffprobe'),'需要 FFmpeg 和 ffprobe')
    def test_public_run_cut_wiring_and_resume(self):
        from listening_boundaries import inspect
        def command(sub,*args):
            p=subprocess.run([sys.executable,str(ROOT/'scripts/listening_pipeline.py'),sub,'--audio',str(self.wav),*map(str,args)],
                             capture_output=True,text=True,encoding='utf-8',timeout=30)
            self.assertEqual(p.returncode,0,p.stderr)
            return json.loads(p.stdout)
        run=command('run','--out',self.work,'--exam',self.exam,'--plan',self.plan,
                    '--source-ledger',self.ledger,'--transcript',self.transcript)
        self.assertEqual(run['stages'][-1]['status'],'machine_checked')
        args=('--out',self.bundle,'--manifest',self.manifest)
        self.assertEqual(command('cut',*args)['status'],'cuts_machine_checked')
        doc={'sections':[self.section]}
        report=wire_audio(doc,self.base,self.bundle)
        self.assertFalse(report['pending']);self.assertEqual(report['questions_with_clip'],2)
        verified=inspect(doc,self.base)['sections'][0]
        self.assertEqual(verified['status'],'machine_checked',verified)
        self.assertEqual(self.section['questions'][1]['audio_context']['evidence_quotes'],['train leaves early'])
        self.assertEqual(command('cut',*args)['cuts']['question']['reused'],['Q1','Q2'])
        question=self.bundle/'questions'/'Q2.mp3'
        correct=lp.sha256(question)
        question.write_bytes((self.bundle/'questions'/'Q1.mp3').read_bytes())
        self.assertEqual(command('cut',*args)['cuts']['question']['reused'],['Q1'])
        self.assertEqual(lp.sha256(question),correct)
