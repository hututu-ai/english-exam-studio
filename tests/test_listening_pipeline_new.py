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
    def test_cpp_probe_default_and_explicit_whisperx(self):
        with patch.object(speech_runtime,'probe',side_effect=AssertionError('local cpp needs no WhisperX probe')):
            self.assertEqual(speech_runtime.choose(cpp_model='ggml-base.bin')['backend'],'whisper.cpp')
        result={'status':'package_ready','python':'/fixture/python','next_step':'short_audio_smoke_test'}
        with patch.object(speech_runtime,'probe',return_value=result) as probe:
            chosen=speech_runtime.choose('/fixture/python',cpp_model='ggml-base.bin')
        probe.assert_called_once_with('/fixture/python')
        self.assertEqual(chosen['backend'],'whisperx')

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


class NativeRecognizer(unittest.TestCase):
    def test_native_word_intervals_preserve_timing_without_splitting_coarse_text(self):
        from audio import cpp_word_rows
        result={'transcription':[
            {'text':'', 'offsets':{'from':0,'to':0}},
            {'text':' Hi!', 'offsets':{'from':310,'to':720}},
            {'text':'two words', 'offsets':{'from':720,'to':1220}}]}
        rows=cpp_word_rows(result)
        self.assertEqual(rows[0]['words'],[{'word':'Hi!','start':.31,'end':.72}])
        self.assertEqual(rows[1],{'text':'two words','start':.72,'end':1.22})
        collapsed={'text':'a','offsets':{'from':720,'to':720}}
        coarse=cpp_word_rows({'transcription':[collapsed,{'text':'train','offsets':{'from':720,'to':1140}}]})
        self.assertEqual(coarse,[{'text':'a train','start':.72,'end':1.14,'unresolved_words':['a']}])
        with self.assertRaisesRegex(ValueError,'整段缺少有效词时间'):
            cpp_word_rows({'transcription':[collapsed]})
        for stamp in ({'from':9},{'from':True,'to':100}):
            with self.subTest(stamp=stamp),self.assertRaisesRegex(ValueError,'第 1 段缺少有效词时间'):
                cpp_word_rows({'transcription':[{'text':'train','offsets':stamp}]})

    def test_model_discovery_respects_explicit_and_installed_weights(self):
        from unittest.mock import patch
        import os
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            supplied=root/'my-model.bin';supplied.touch()
            candidates=[{'path':str(root/file)} for file in ('for-tests-ggml.bin','ggml-base.bin','ggml-large-v3.bin')]
            with patch.object(lp,'whisper_bin',return_value='whisper-cli'),patch('doctor.find_models',return_value=candidates),patch.dict(os.environ,{'WHISPER_MODEL':''}):
                self.assertEqual(lp.installed_cpp_model(),root/'ggml-base.bin')
                self.assertEqual(lp.installed_cpp_model('large-v3'),root/'ggml-large-v3.bin')
                self.assertIsNone(lp.installed_cpp_model('small.en'))
                self.assertEqual(lp.installed_cpp_model(str(supplied)),supplied)
            with patch.object(lp,'whisper_bin',return_value=None):
                self.assertIsNone(lp.installed_cpp_model(str(supplied)))

    def test_decoder_failure_stops_before_asr(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(lp,'run',return_value=(1,'','bad input')),patch.object(lp,'whisper_rows') as asr:
            with self.assertRaisesRegex(ValueError,'听力原音解码失败：bad input'):
                lp.transcribe_cpp('bad.wav',Path('model.bin'),'test',4,temp,10)
            asr.assert_not_called()

    def test_native_recognizer_returns_timeout_and_out_of_range_failures(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(lp,'run',return_value=(0,'','')),patch.object(lp,'whisper_supports_no_gpu',return_value=True):
            with patch.object(lp.time,'monotonic',side_effect=[1.,22.]),self.assertRaisesRegex(ValueError,'转写时间预算已用完'):
                lp.transcribe_cpp('fixture',Path('model.bin'),'test',4,temp,10)
            with patch.object(lp,'whisper_rows',return_value=[{'text':'later','start':0,'end':12}]),self.assertRaisesRegex(ValueError,'识别词时间超出本次原音时长'):
                lp.transcribe_cpp('fixture',Path('model.bin'),'test',4,temp,10)

    def test_default_run_uses_installed_native_backend_without_external_transcript(self):
        fixture=AutomaticListeningCuts()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.args.transcript=None
        with patch.object(lp,'runtime_probe',side_effect=AssertionError('local weights precede an importable WhisperX')),\
             patch.object(lp,'installed_cpp_model',return_value=Path('ggml-base.bin')),\
             patch.object(lp,'transcribe_cpp',return_value=fixture.raw) as recognize:
            report=lp.execute(fixture.args)
        self.assertEqual(recognize.call_count,1)
        self.assertEqual(report['stages'][1]['backend'],'whisper.cpp')
        self.assertEqual(report['stages'][-1]['checked_question_ids'],['1','2'])
        evidence=lp.read_data(fixture.manifest)['machine_inputs']
        self.assertNotIn('input_transcript_file',evidence)

    def test_long_candidate_with_one_mistranscribed_word_keeps_real_timestamps(self):
        words=['w'+str(n) for n in range(93)]
        paper=' '.join(words)
        words[48]='wrongword'
        rows=[{'start':i*.25,'end':i*.25+.21,'text':word} for i,word in enumerate(words)]
        exam={'sections':[{'id':'L1','kind':'listening','paragraphs':[{'text':paper}],'questions':[{'id':'7'}]}]}
        windows=lp.group_windows(exam,{'segments':rows},24)
        self.assertFalse(windows['issues'])
        group=windows['segments'][0]
        self.assertAlmostEqual(group['start'],0);self.assertAlmostEqual(group['end'],23.61)
        self.assertLess(group['score'],1)
        aligned=lp.timed_words_alignment(windows,{'segments':rows,'source_audio_sha256':'same'})
        passed,issues=lp.assess_rows(exam,{'segments':rows,'source_audio_sha256':'same'},aligned,'same',24)
        self.assertFalse(passed);self.assertIn('未逐词对齐',issues[0]);self.assertIn('7',issues[0])

    def test_paper_without_script_points_to_generator_resume_and_avoids_asr_rerun(self):
        fixture=AutomaticListeningCuts();fixture.setUp();self.addCleanup(fixture.doCleanups)
        section={**fixture.section,'paragraphs':[]}
        lp.save(fixture.exam,{'sections':[section]})
        fixture.args.transcript=None
        with patch.object(lp,'installed_cpp_model',return_value=Path('model.bin')),patch.object(lp,'transcribe_cpp',return_value=fixture.raw):
            result=lp.execute(fixture.args)
        issues=result['stages'][-1]['issues']
        self.assertIn('L1（题号 1, 2）',issues[0]);self.assertIn('同源转写',issues[0])
        repair=result['recovery'];self.assertEqual(repair['source_audio_sha256'],fixture.source)
        resume=repair['resume_argv'];self.assertEqual(resume[resume.index('--transcript')+1],repair['transcript_file'])
        self.assertFalse(fixture.manifest.exists())
        lp.save(fixture.exam,{'sections':[fixture.section]})
        fixture.args.transcript=repair['transcript_file']
        with patch.object(lp,'transcribe_cpp',side_effect=AssertionError('do not repeat completed ASR')):
            rerun=lp.execute(fixture.args)
        self.assertEqual(rerun['stages'][-1]['status'],'machine_checked')

    def test_collapsed_word_blocks_only_its_group_and_never_gets_invented_timing(self):
        rows=[{'start':0.,'end':1.,'text':'a train','unresolved_words':['a']},
              {'start':2.,'end':2.5,'text':'tomorrow.'}]
        windows={'segments':[{'id':'L1','start':0,'end':1,'text':'a train'},
                             {'id':'L2','start':2,'end':2.5,'text':'tomorrow.'}]}
        raw={'segments':rows,'source_audio_sha256':'paper'}
        self.assertIsNone(lp.timed_words_alignment(windows,raw))
        partial=lp.timed_words_alignment(windows,raw,partial=True)
        self.assertEqual(partial['issues'][0]['unresolved'],['a'])
        self.assertEqual(partial['segments'][0]['words'],[])
        self.assertEqual(partial['segments'][1]['words'],[{'word':'tomorrow.','start':2.,'end':2.5}])

    def test_explicit_whisperx_model_or_python_respects_backend_selection(self):
        fixture=AutomaticListeningCuts();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.args.transcript=None
        for model,python in [('medium.en',None),(None,sys.executable)]:
            fixture.args.model=model;fixture.args.python=python
            with self.subTest(model=model,python=python),patch.object(lp,'runtime_probe',return_value={'status':'needs_setup'}),patch.object(lp,'installed_cpp_model',side_effect=AssertionError('honor explicit WhisperX choice')):
                self.assertEqual(lp.execute(fixture.args)['stages'][-1]['status'],'needs_setup')

    @unittest.skipUnless(find_tool('ffmpeg'),'需要 FFmpeg 测量输入声音的真实长停顿')
    def test_long_measured_silence_separates_asr_chunks_and_short_pause_stays_inside(self):
        import array,math
        from audio import cpp_batch_words
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);audio=root/'source.wav'
            rate=16000
            tone=array.array('h',[int(7000*math.sin(i*2*math.pi*400/rate)) for i in range(rate)]).tobytes()
            with wave.open(str(audio),'wb') as writer:
                writer.setparams((1,2,rate,0,'NONE',''))
                writer.writeframes(tone+b'\0\0'*(rate//4)+tone+b'\0\0'*(3*rate)+tone)
            def emit_measured_output(command,**kwargs):
                chunks=[x for x in command if isinstance(x,Path) and x.suffix=='.wav']
                self.assertEqual(len(chunks),2)
                for path in chunks:
                    with wave.open(str(path)) as src:
                        self.assertGreater(src.getnframes()/rate,1.)
                    Path(str(path)+'.json').write_text(json.dumps({'transcription':[{'text':' train','offsets':{'from':200,'to':450}}]}),encoding='utf-8')
                return ''
            with patch('audio.whisper_exe',return_value='fixture-recognizer'),patch('audio.run',side_effect=emit_measured_output) as recognize,patch.object(lp,'whisper_supports_no_gpu',return_value=False):
                raw=lp.transcribe_cpp(audio,Path('fixture.bin'),lp.sha256(audio),6.25,root,30)
            self.assertEqual(recognize.call_count,1)
            self.assertEqual(len(raw['recognition_spans']),2)
            first,second=raw['recognition_spans']
            self.assertAlmostEqual(first[1],2.37,places=2);self.assertAlmostEqual(second[0],5.13,places=2)
            self.assertEqual(raw['segments'][0]['start'],.2)
            self.assertAlmostEqual(raw['segments'][1]['words'][0]['start'],5.33,places=2)

    def test_complete_repeat_supersedes_first_reading_with_a_collapsed_word(self):
        words=['Take','a','train.'];text=' '.join(words)
        rows=[{'start':0,'end':.5,'text':'Take a','unresolved_words':['a']},
              {'start':.5,'end':1,'text':'train.'}]+[
                 {'start':i+4,'end':i+4.4,'text':w} for i,w in enumerate(words)]
        exam={'sections':[{'id':'L1','kind':'listening','paragraphs':[{'text':text}]}]}
        selected=lp.group_windows(exam,{'segments':rows},7)['segments'][0]
        self.assertAlmostEqual(selected['start'],3.7)

    def test_question_context_uses_paper_punctuation_for_mid_sentence_and_final_abbreviations(self):
        for spelling in ('PhD','Ph.D.'):
            with self.subTest(spelling=spelling):
                paper=f'She is a {spelling} student. She travels.'
                ws='She is a Ph.D. student. She travels.'.split()
                words=[{'word':w,'start':i,'end':i+.25} for i,w in enumerate(ws)]
                section={'id':'L1','paragraphs':[{'id':'p','text':paper}],
                         'questions':[{'id':'1','evidence':[{'quote':'student','paragraph_id':'p'}]}]}
                aligned={'segments':[{'id':'L1','words':words,'start':0,'end':8}]}
                r=lp.question_contexts({'sections':[section]},aligned)
                self.assertFalse(r['issues']);self.assertEqual(r['segments'][0]['context'],'She is a Ph.D. student.')
        section['paragraphs'][0]['text']='She has a Ph.D. She travels.'
        aligned['segments'][0]['words']=[{'word':w,'start':i,'end':i+.25} for i,w in enumerate('She has a Ph.D. She travels.'.split())]
        section['questions'][0]['evidence'][0]['quote']='travels'
        self.assertEqual(lp.question_contexts({'sections':[section]},aligned)['segments'][0]['context'],'She travels.')
