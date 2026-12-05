import json
import math
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from audio import run
from audio_wiring import sha256
from listening_boundaries import check_window, inspect
from listening_delivery import check
from platform_tools import find_tool
from quality_gate import audit_exam


def write_audio(path, samples, rate=8000):
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, rate, 0, 'NONE', ''))
        stream.writeframes(samples)


class ListeningBoundaries(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.samples = b''.join(struct.pack('<h', int(9000*math.sin(i/19 + i*i/1e7))) for i in range(24000))
        write_audio(self.base/'full.wav', self.samples)
        write_audio(self.base/'group.wav', self.samples[8000:40000])  # 0.5–2.5s, actual PCM.
        self.text = 'Turn left after the old school.'
        self.rows = [{'start':0.6,'end':2.3,'text':self.text}]
        self.transcript = {'source_audio_sha256':sha256(self.base/'full.wav'),'segments':self.rows}
        self.section = {'id':'L1','kind':'listening','audio':'group.wav','audio_scope':'text',
                        'paragraphs':[{'id':'p1','text':self.text}],'questions':[],
                        'audio_alignment':{'boundary':'machine_checked','full_start':0.5,'full_end':2.5,
                                           'transcript_file':'transcript.json'}}
        self.exam = {'sections':[self.section],'full_audio':'full.wav'}
        self.refresh_transcript()
        self.plan = {'listening_delivery':{'mode':'groups','confirmed':True,'teacher_response':'本课只要题组录音'}}
        self.ledger = self.base/'ledger.json'
        self.ledger.write_text(json.dumps({'sections':[self.section], 'sources':[
            {'role':'audio','path':'full.wav','sha256':sha256(self.base/'full.wav')}]}),encoding='utf-8')

    def refresh_transcript(self):
        path = self.base/'transcript.json'
        path.write_text(json.dumps(self.transcript),encoding='utf-8')
        self.section['audio_alignment']['transcript_sha256'] = sha256(path)

    def result(self):
        return inspect(self.exam,self.base)['sections'][0]

    def test_exact_window_can_pass_both_delivery_and_quality_gates(self):
        row = self.result()
        self.assertEqual(row['status'],'machine_checked')
        self.assertEqual(row['comparison'],'pcm_frames')
        self.assertEqual(row['clip_sha256'],sha256(self.base/'group.wav'))
        self.assertEqual((row['start'],row['end']),(0.5,2.5))
        self.assertIn(row['opening_quote'],self.text)
        self.assertEqual(check(self.exam,self.plan,self.base)['status'],'segmented')
        self.assertFalse(audit_exam(self.exam,self.base,self.ledger)['errors'])

    def test_forged_flag_and_different_clip_with_the_same_duration(self):
        write_audio(self.base/'group.wav',self.samples[:32000])
        self.assertEqual(self.result()['status'],'needs_alignment')
        self.assertIn('audio_machine_boundary',[r['code'] for r in audit_exam(self.exam,self.base,self.ledger)['errors']])
        with self.assertRaisesRegex(ValueError,'WAV 内容与原音'):check(self.exam,self.plan,self.base)

    def test_machine_question_rebuilds_its_evidence_range_and_recorded_sound(self):
        from listening_pipeline import question_contexts
        words=[{'word':word,'start':.65+i*.2,'end':.8+i*.2} for i,word in enumerate(self.text.split())]
        self.section['audio_alignment']['words']=words
        q={'id':'1','audio':'Q1.wav','evidence':[{'quote':'the old school','paragraph_id':'p1'}]}
        self.section['questions']=[q]
        group={'id':'L1','start':.5,'end':2.5,'words':words}
        located=question_contexts(self.exam,{'segments':[group]})['segments'][0]
        a,b=located['start'],located['end']
        q['audio_context']={'verification_mode':'machine_checked','selection_reason':'原文引句唯一匹配',
                            'start':round(a-.5,3),'end':round(b-.5,3),'full_start':a,'full_end':b,
                            'evidence_quotes':located['evidence_quotes'],'context':located['context']}
        start,end=2*round(a*8000),2*round(b*8000)
        write_audio(self.base/'Q1.wav',self.samples[start:end])
        self.assertEqual(self.result()['question_clips'][0]['clip_sha256'],sha256(self.base/'Q1.wav'))
        ctx=q['audio_context']
        for field,wrong,reason in [
            ('context','An unrelated sentence.','引文和句子范围与该题重新定位的结果不符'),
            ('full_start',a+.1,'切点与依据逐词时间重新定位的结果不符'),
            ('end',ctx['end']+.1,'题组内时间与原音绝对时间不符'),
        ]:
            with self.subTest(field=field):
                previous=ctx[field];ctx[field]=wrong
                self.assertEqual(self.result()['reason'],'第 1 题：'+reason)
                ctx[field]=previous
        q['evidence'][0]['quote']='not said in the recording'
        self.assertIn('逐题边界需重新定位：第 1 题',self.result()['reason'])
        q['evidence'][0]['quote']='the old school'
        write_audio(self.base/'Q1.wav',self.samples[:1600])
        self.assertEqual(self.result()['reason'],'第 1 题：逐题音频实测时长与证据区间不符')
        write_audio(self.base/'Q1.wav',self.samples[:end-start])
        self.assertIn('第 1 题：WAV 内容与原音相同时间窗不一致',self.result()['reason'])
        with self.assertRaisesRegex(ValueError,'第 1 题'):check(self.exam,{},self.base)

    def test_two_unique_anchors_can_genuinely_need_the_whole_sentence(self):
        from listening_pipeline import question_contexts
        words=[{'word':w,'start':.65+i*.3,'end':.8+i*.3} for i,w in enumerate(self.text.split())]
        self.section['audio_alignment']['words']=words
        self.section['audio_duration']=2.0
        questions=[{'id':str(i),'audio':f'Q{i}.wav','stem':f'Question {i}?','options':{'A':'yes','B':'no'},'answer':'A',
                    'evidence':[{'paragraph_id':'p1','quote':phrase}]}
                   for i,phrase in enumerate(('Turn left','old school'),1)]
        self.section['questions']=questions
        timeline={'id':'L1','start':.5,'end':2.5,'words':words}
        rows=question_contexts(self.exam,{'segments':[timeline]})['segments']
        self.assertEqual([(r['start'],r['end']) for r in rows],[(.5,2.5),(.5,2.5)])
        for q,row in zip(questions,rows):
            q['audio_context']={'verification_mode':'machine_checked','start':0,'end':2,
                                'full_start':.5,'full_end':2.5,'evidence_quotes':row['evidence_quotes'],'context':row['context']}
            write_audio(self.base/q['audio'],self.samples[8000:40000])
        self.rows[0]['end']=2.4;self.refresh_transcript()
        ledger=json.loads(self.ledger.read_text(encoding='utf-8'));ledger['sections']=[self.section]
        self.ledger.write_text(json.dumps(ledger),encoding='utf-8')
        self.assertEqual([r['question_id'] for r in self.result()['question_clips']],['1','2'])
        def codes():return [r['code'] for r in audit_exam(self.exam,self.base,self.ledger)['errors']]
        self.assertEqual(codes(),[])
        # A duplicated evidence phrase cannot justify copying the whole recording twice.
        questions[1]['evidence'][0]['quote']='Turn left'
        self.assertIn('question_audio_cloned',codes())
        questions[1]['evidence'][0]['quote']='old school'
        # A manual label for the group cannot clear the old guard for unverified question clips.
        self.section['audio_alignment']['boundary']='verified'
        for q in questions:q['audio_context'].pop('verification_mode')
        self.assertIn('question_audio_cloned',codes())

    def test_changed_recording_and_stale_transcript(self):
        write_audio(self.base/'full.wav',self.samples[::-1])
        self.assertIn('原音指纹不符',self.result()['reason'])
        self.transcript['source_audio_sha256'] = sha256(self.base/'full.wav')
        (self.base/'transcript.json').write_text(json.dumps(self.transcript),encoding='utf-8')
        self.assertIn('转写文件与登记指纹不符',self.result()['reason'])

    def test_old_manual_record_and_whole_recording_have_distinct_outcomes(self):
        self.section['audio_alignment'] = {'boundary':'verified','mode':'manual'}
        self.assertEqual(self.result()['status'],'needs_alignment')
        self.assertEqual(check(self.exam,self.plan,self.base)['status'],'segmented')
        self.section['audio_scope'] = 'full_paper'
        self.assertEqual(self.result()['status'],'not_segmented')

    def test_silent_window_missing_pages_and_faked_anchor_are_not_verified(self):
        self.section['audio_alignment']['closing_quote']='Turn left'
        self.assertIn('登记的首尾引文偏离本段边界',self.result()['reason'])
        del self.section['audio_alignment']['closing_quote']
        write_audio(self.base/'full.wav',bytes(len(self.samples)))
        write_audio(self.base/'group.wav',bytes(32000))
        self.transcript['source_audio_sha256']=sha256(self.base/'full.wav')
        self.refresh_transcript()
        self.assertIn('当前窗口全为静音，无法确认实际语音边界',self.result()['reason'])
        (self.base/'transcript.json').unlink()
        self.assertIn('同源时间转写',self.result()['reason'])

    def test_only_groups_with_overlapping_windows_need_attention(self):
        other={**self.section,'id':'L2'}
        self.exam['sections'].append(other)
        results=inspect(self.exam,self.base)['sections']
        self.assertEqual([r['status'] for r in results],['needs_alignment','needs_alignment'])
        self.assertIn('L1 与 L2',results[0]['reason'])
        self.rows.extend([{'start':6,'end':8,'text':'Other group.'},{'start':7,'end':9,'text':'More.'}])
        self.assertIn('opening_quote',check_window(self.section['paragraphs'],self.rows,0.5,2.5))

    def test_dotted_abbreviations_match_without_changing_numbers_or_original_quotes(self):
        paper='A Ph.D. student studied in the U.S. for 2.1 years.'
        self.section['paragraphs'][0]['text']=paper
        self.rows[0]['text']='A PhD student studied in the US for 2.1 years.'
        self.refresh_transcript()
        checked=self.result()
        self.assertEqual(checked['status'],'machine_checked',checked)
        self.assertEqual(checked['opening_quote'],'A Ph.D. student studied in the')
        self.assertIn('U.S.',checked['closing_quote'])
        for wrong in [self.rows[0]['text'].replace('US','UK'), self.rows[0]['text'].replace('2.1','21')]:
            self.rows[0]['text']=wrong;self.refresh_transcript()
            self.assertIn('本段时间转写与原文未逐词对齐',self.result()['reason'])

    def test_partial_rows_missing_negation_and_forced_text_cannot_prove_edges(self):
        for start,end,reason in [(1,2.5,'切点截断了转写行或没有有效转写'),
                                 (.5,1.5,'切点截断了转写行或没有有效转写'),
                                 (0,2.5,'切点与首尾转写相距过远')]:
            with self.assertRaisesRegex(ValueError,reason):check_window(self.section['paragraphs'],self.rows,start,end)
        with self.assertRaisesRegex(ValueError,'本题组缺少足以定位首尾的听力原文'):
            check_window([{'text':'Yes.'}],self.rows,.5,2.5)
        with self.assertRaisesRegex(ValueError,'时间转写的区间或顺序有误'):
            check_window(self.section['paragraphs'],[{'start':3,'end':2,'text':self.text}],.5,2.5)
        with self.assertRaisesRegex(ValueError,'当前题组转写行重叠或乱序'):
            check_window(self.section['paragraphs'],self.rows+self.rows,.5,2.5)
        with self.assertRaisesRegex(ValueError,'本段时间转写与原文未逐词对齐'):
            check_window([{'text':'Do not '+self.text}],self.rows,.5,2.5)
        with self.assertRaisesRegex(ValueError,'本段时间转写与原文未逐词对齐'):
            check_window(self.section['paragraphs'],[{**self.rows[0], 'text':'下面请听 '+self.text}],.5,2.5)
        self.rows[0]['alignment_text']=self.text
        self.refresh_transcript()
        self.assertIn('独立',self.result()['reason'])

    def test_unmatched_sample_rate_and_actual_clip_length(self):
        clip=self.base/'group.wav'
        write_audio(clip,self.samples[:32000]*2,rate=16000)
        self.assertIn('WAV 采样格式不同，不能逐帧核验该切片',self.result()['reason'])
        # One extra frame still lies inside the duration fallback's 250 ms tolerance.
        write_audio(clip,self.samples[:32002])
        self.assertIn('WAV 实际帧数与原音时间窗不符',self.result()['reason'])
        write_audio(clip,self.samples[:16000])
        self.assertIn('切片实测时长或时间窗与原音不符',self.result()['reason'])

    @unittest.skipUnless(find_tool('ffmpeg') and find_tool('ffprobe'),'需要 FFmpeg/ffprobe')
    def test_encoded_mp3_reproduces_the_original_window_after_relocation(self):
        clip = self.base/'group.mp3'
        cmd = [find_tool('ffmpeg'),'-y','-v','error','-threads',2,'-ss',0.5,'-i',self.base/'full.wav',
               '-t',2,'-map','0:a:0','-ac','1','-ar','24000','-c:a','libmp3lame','-b:a','64k',clip]
        run(cmd);self.section['audio']=clip.name
        self.assertEqual(self.result()['comparison'],'reencoded_mp3_sha256')
        cmd[7]=0
        run(cmd)
        self.assertIn('MP3 不一致',self.result()['reason'])
        flac=self.base/'group.flac'
        run([find_tool('ffmpeg'),'-v','error','-i',self.base/'group.wav',flac])
        self.section['audio']=flac.name
        self.assertIn('此切片格式无法和原音逐帧比对',self.result()['reason'])
        write_audio(self.base/'full.wav',bytes(len(self.samples)))
        self.transcript['source_audio_sha256']=sha256(self.base/'full.wav')
        self.refresh_transcript();cmd[7]=0.5;run(cmd)
        self.section['audio']=clip.name
        self.assertIn('当前窗口无可测语音信号，请检查原音或切点',self.result()['reason'])


if __name__=='__main__':unittest.main()
