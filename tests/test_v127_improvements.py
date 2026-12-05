"""Regression tests for v1.0.127 improvements:
- align_whisperx single-digit interpolation instead of aborting whole exam
- listening_pipeline contraction/number normalization, fuzzy context match, faster-whisper fast path & partial cuts
- listening_delivery partial fallback mode
- speech_runtime faster-whisper default & China mirror config
- build.py auto-computed quick_words.occurrences, text-based blanks & curly-quote snapping
- teaching_review focused scope & incremental --merge preservation
- task_contract quoted Windows path cleaning
"""
import copy,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import align_whisperx,build,listening_delivery,listening_pipeline as lp,speech_runtime,task_contract,teaching_review as tr

BASE_READING=json.loads((ROOT/'examples/demo-reading.json').read_text(encoding='utf-8'))

class AlignInterpolationTests(unittest.TestCase):
    def test_isolated_missing_digit_is_interpolated_with_warning(self):
        issues=[];warnings=[]
        raw=[{'word':'at','start':0.2,'end':0.4},{'word':'8:30'},{'word':'tomorrow.','start':0.9,'end':1.3}]
        words=align_whisperx._resolve_word_segments(raw,10.0,2.0,'L1',issues,warnings)
        self.assertEqual(issues,[])
        self.assertEqual(len(warnings),1)
        self.assertEqual(warnings[0]['word'],'8:30')
        self.assertEqual(len(words),3)
        self.assertTrue(words[1]['interpolated'])
        self.assertGreater(words[1]['end'],words[1]['start'])
        self.assertAlmostEqual(words[1]['start'],10.4,places=2)
        self.assertAlmostEqual(words[1]['end'],10.9,places=2)

class ListeningResilienceTests(unittest.TestCase):
    def test_contraction_and_number_normalization_matches_group(self):
        exam={'sections':[{'id':'L1','kind':'listening','paragraphs':[{'id':'p','text':"I don't think 15 pounds is expensive."}],'questions':[{'id':'1'}]}]}
        rows=[{'start':5.0,'end':10.0,'text':'I do not think fifteen pounds is expensive'}]
        r=lp.group_windows(exam,{'segments':rows},20.0)
        self.assertEqual(r['issues'],[])
        self.assertEqual(len(r['segments']),1)

    def test_fuzzy_question_context_recovers_minor_asr_drift(self):
        words=[{'word':w,'start':i*0.5,'end':i*0.5+0.4} for i,w in enumerate(['We','really','enjoyed','the','summer','concert','last','night.'])]
        exam={'sections':[{'id':'L1','questions':[{'id':'1','evidence':[{'quote':'really enjoy the summer concert'}]}]}]}
        r=lp.question_contexts(exam,{'segments':[{'id':'L1','start':0,'end':5,'words':words}]})
        self.assertEqual(r['issues'],[])
        self.assertTrue(r['segments'][0]['fuzzy_match'])
        self.assertTrue(r['warnings'])

    def test_faster_whisper_word_timestamps_skip_pytorch_alignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            exam_path=root/'exam.json';tr_path=root/'tr.json'
            exam_path.write_text(json.dumps({'sections':[{'id':'L1','kind':'listening','paragraphs':[{'id':'p','text':'The train arrives at nine.'}],'questions':[{'id':'1','evidence':[{'quote':'arrives at nine'}]}]}]}),encoding='utf-8')
            tr_path.write_text(json.dumps({'backend':'faster_whisper','source_audio_sha256':'same','segments':[{'start':1.0,'end':4.0,'text':'The train arrives at nine.','words':[{'word':'The','start':1.0,'end':1.3},{'word':'train','start':1.3,'end':1.8},{'word':'arrives','start':1.8,'end':2.4},{'word':'at','start':2.4,'end':2.7},{'word':'nine.','start':2.7,'end':3.5}]}]}),encoding='utf-8')
            args=SimpleNamespace(out=str(root/'out'),audio='a.wav',exam=str(exam_path),transcript=str(tr_path),python=None,cache=str(root/'cache'),model='base.en',seconds=30,windows=None,hf_endpoint=None)
            with patch.object(lp,'sha256',return_value='same'),patch.object(lp,'probe',return_value=10.0),patch.object(lp,'runtime_probe',side_effect=AssertionError('should not probe WhisperX when word_timestamps exist')):
                log=lp.execute(args)
            stages={s['name']:s for s in log['stages']}
            self.assertEqual(stages['alignment']['backend'],'faster_whisper_word_timestamps')
            self.assertEqual(stages['contexts']['issues'],[])

    def test_allow_partial_cut_and_partial_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            m={'source_audio_sha256':'same','expected_group_ids':['L1'],'expected_question_ids':['1','2'],'issues':['第 2 题未匹配'],
               'segments':[{'id':'L1','question_ids':['1','2'],'verified':True,'evidence':'已试听核对整段题组首尾边界与内容'},
                           {'id':'Q1','group_id':'L1','question_ids':['1'],'verified':True,'evidence':'已试听核对第 1 题完整语境首尾'}]}
            mp=root/'m.json';mp.write_text(json.dumps(m),encoding='utf-8')
            args=SimpleNamespace(out=str(root/'out'),audio='a.wav',manifest=str(mp),transcript=None,allow_partial=True)
            with patch.object(lp,'sha256',return_value='same'),patch.object(lp,'cut',return_value={}):
                res=lp.finalize(args)
            self.assertEqual(res['status'],'cuts_partial_verified')
            self.assertEqual(res['missing_question_clips'],['2'])
            (root/'g.mp3').write_bytes(b'g');(root/'q1.mp3').write_bytes(b'q1')
            doc={'sections':[{'id':'L1','kind':'listening','audio':'g.mp3','audio_scope':'text','audio_alignment':{'mode':'manual','boundary':'verified'},
                              'questions':[{'id':'1','audio':'q1.mp3','audio_context':{'selection_reason':'完整语境'}},{'id':'2'}]}]}
            report=listening_delivery.check(doc,{'listening_delivery':{'mode':'partial'}},root)
            self.assertEqual(report['status'],'partial_segmented')
            self.assertEqual(report['fallback_questions'],['2'])

class SpeechRuntimeMirrorTests(unittest.TestCase):
    def test_cn_mirror_config_and_default_faster_whisper(self):
        cfg=speech_runtime.mirror_config('cn')
        self.assertIn('tuna.tsinghua.edu.cn',cfg['pip_index'])
        self.assertIn('hf-mirror.com',cfg['hf_endpoint'])
        with tempfile.TemporaryDirectory() as tmp,patch.object(speech_runtime,'probe',return_value={'status':'needs_setup'}):
            plan=speech_runtime.prepare(Path(tmp)/'env')
        self.assertEqual(plan['engine'],'faster_whisper')
        self.assertIn('免 PyTorch',plan['changes'])

class BuildAutoComputeTests(unittest.TestCase):
    def test_auto_occurrences_text_blanks_and_curly_quote_snap(self):
        exam=copy.deepcopy(BASE_READING)
        sec=exam['sections'][0]
        # 1. Omit quick_words.occurrences -> build auto-computes
        sec['quick_words'][0].pop('occurrences',None)
        # 2. Text-based blank without start/end -> build auto-resolves indices
        p0=sec['paragraphs'][0]
        first_word=p0['text'].split()[0].strip('.,!?;:"\'')
        sec['blanks']=[{'paragraph_id':p0['id'],'text':first_word,'purpose':'测试自动算下标','question_ids':[sec['questions'][0]['id']]}]
        # 3. Curly quotes / extra spaces in evidence quote -> auto-snapped to exact source substring
        orig_quote=sec['questions'][0]['evidence'][0]['quote']
        sec['questions'][0]['evidence'][0]['quote']=orig_quote.replace("'","’").replace(' ','  ',1)
        report=build.validate(exam)
        self.assertEqual(report['status'],'structural_checks_passed')
        self.assertIsInstance(sec['quick_words'][0]['occurrences'],int)
        self.assertGreaterEqual(sec['quick_words'][0]['occurrences'],1)
        self.assertIsInstance(sec['blanks'][0]['start'],int)
        self.assertEqual(p0['text'][sec['blanks'][0]['start']:sec['blanks'][0]['end']].lower(),first_word.lower())
        self.assertEqual(sec['questions'][0]['evidence'][0]['quote'],orig_quote)

class FocusedTeachingReviewTests(unittest.TestCase):
    def test_focused_scope_aggregates_section_and_merges_incrementally(self):
        exam=copy.deepcopy(BASE_READING)
        sec=exam['sections'][0]
        p=sec['paragraphs'][0]
        review=tr.draft(exam,scope='focused')
        self.assertEqual(review['scope'],'focused')
        self.assertEqual([x['id'] for x in review['items']],[f"{sec['id']}/section_review"])
        review['items'][0].update(status='accepted',reviewer='unit',judgment='已核对本节所有生词、重点词汇与篇章结构的原文对应。',
                                   evidence=[{'paragraph_id':p['id'],'quote':p['text'][:20],'reason':'确认词义与段落主旨紧扣原文。'}])
        self.assertEqual(tr.validate(exam,review,ROOT)['errors'],[])
        # Minor unrelated edit in question analysis does not invalidate focused section_review; merge preserves accepted
        exam2=copy.deepcopy(exam)
        exam2['sections'][0]['questions'][0]['analysis']+='（补充说明）'
        merged=tr.draft(exam2,scope='focused',previous=review)
        self.assertEqual(merged['items'][0]['status'],'accepted')
        self.assertEqual(tr.validate(exam2,merged,ROOT)['errors'],[])

class QuotedPathCleaningTests(unittest.TestCase):
    def test_windows_copied_path_with_quotes_is_cleaned(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample=Path(tmp)/'听力 2026.mp3';sample.write_bytes(b'mp3')
            records=task_contract.material_records([f'audio="{sample}"'])
            self.assertEqual(records[0]['role'],'audio')
            self.assertEqual(Path(records[0]['path']),sample.resolve())

class BundledFfmpegAndQaPrefillTests(unittest.TestCase):
    def test_ffmpeg_duration_fallback_parses_stderr(self):
        import platform_tools
        fake=SimpleNamespace(returncode=1,stdout='',stderr='Duration: 00:01:25.50, start: 0.000000\nStream #0:0: Audio: mp3, 24000 Hz, mono\n')
        with patch('subprocess.run',return_value=fake):
            dur=platform_tools.ffmpeg_duration('demo.mp3',ffmpeg='ffmpeg')
        self.assertAlmostEqual(dur,85.5,places=2)

    def test_qa_report_prefill_machine_keeps_human_items_pending(self):
        import qa_report
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            (out/'build-report.json').write_text(json.dumps({'profile':'full','delivery_status':'browser_checked','pending_items':[]}),encoding='utf-8')
            (out/'answer-audit.json').write_text(json.dumps({'counts':{'official':5,'inferred':0,'sample':0,'unresolved':0},'review':[],'blocking':[]}),encoding='utf-8')
            (out/'browser-check.json').write_text(json.dumps({'status':'passed','checks':[{'name':'播放听力'}],'skipped':[]}),encoding='utf-8')
            items,report,_=qa_report.collect(out)
            rendered=qa_report.render(items,report,prefill_machine=True)
            self.assertIn('- [x] 引文锚定',rendered)
            self.assertIn('- [x] 逐字重复项：无',rendered)
            self.assertIn('- [ ] 原件识别：',rendered)
            (out/'qa-report.md').write_text(rendered,encoding='utf-8')
            check=qa_report.check(out)
            # Human items remain pending until agent fills them
            self.assertEqual(check['status'],'needs_fix')
            self.assertGreater(check['concluded'],0)

    def test_lesson_template_has_partial_audio_fallback_and_quick_font(self):
        html=(ROOT/'assets/lesson.html').read_text(encoding='utf-8')
        self.assertIn('question-audio-fallback',html)
        self.assertIn('quickFontGroup',html)
        version=(ROOT/'VERSION').read_text(encoding='utf-8').strip()
        self.assertIn(f'讲卷鸭官方模板 · v{version}',html)

if __name__=='__main__':unittest.main()
