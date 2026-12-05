import base64,contextlib,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'tests')]
import build,make_browser_fixture as fixture
from test_verify_output_gates import VerifyOutputGates
class PortableGates(VerifyOutputGates):
    def test_export_template_tamper(self):
        d=self.payload();d['_export_template']=base64.b64encode(b'bad').decode();self.rewrite_payload(d);self.assert_refused('单文件导出模板与当前模板不一致')
    def test_image_tamper(self):
        d=self.payload();name=next(iter(d['_embedded_images']));d['_embedded_images'][name]='data:image/png;base64,YmFk';self.rewrite_payload(d);self.assert_refused('内嵌图像与来源文件不一致')
    def test_image_escape(self):
        d=self.payload();d['_embedded_images']['../bad']='data:image/png;base64,YmFk';self.rewrite_payload(d);self.assert_refused('内嵌图像路径越界')
    def test_portable_template_and_all_images_present(self):
        d=self.payload();self.assertEqual(base64.b64decode(d['_export_template']).decode(),(ROOT/'assets/lesson.html').read_text(encoding='utf-8'));pages=[s['origin']['page_images'] for s in d['sections'] if s.get('origin')]
        self.assertEqual(len(pages),2)
        self.assertEqual(pages[0],pages[1])
        self.assertEqual(set(d['_embedded_images']),set(pages[0]))
        self.assertEqual(len(d['_embedded_images']),2)
    def test_portable_copy_requires_all_images_and_its_export_template(self):
        d=self.payload();name=next(iter(d['_embedded_images']));value=d['_embedded_images'].pop(name)
        self.rewrite_payload(d);self.assert_refused('内嵌图像与课件登记的图片不一致')
        d['_embedded_images'][name]='assets/relative.png';self.rewrite_payload(d);self.assert_refused('内嵌图像格式无效')
        d['_embedded_images'][name]=value;d.pop('_export_template');self.rewrite_payload(d);self.assert_refused('缺少单文件导出模板')
class AudioConversion(unittest.TestCase):
    def test_distinct_media_with_colliding_names_retain_the_right_bytes(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);data=fixture.paper_document(base);out=base/'out'
            # The same basename arises for a section called Q1 and its first question.
            section=data['sections'][0];section['id']='q1';data.pop('full_audio')
            src,ledger=fixture.write_paper(base,data)
            with contextlib.redirect_stdout(io.StringIO()):build._render(src,out,ledger)
            actual=json.loads((out/'exam.json').read_text(encoding='utf-8'))['sections'][0]
            audio=actual['audio'];clip=actual['questions'][0]['audio']
            self.assertNotEqual(clip.casefold(),audio.casefold())
            self.assertEqual((out/clip).read_bytes(),(base/'q1.wav').read_bytes())
            self.assertEqual((out/audio).read_bytes(),(base/'full.wav').read_bytes())

    @unittest.skipUnless(build.find_tool('ffmpeg') and build.find_tool('ffprobe'), '需要 FFmpeg 和 ffprobe')
    def test_transcoded_full_recording_retains_the_original_for_clip_verification(self):
        from audio import run
        from audio_wiring import sha256
        from listening_boundaries import inspect
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            document = fixture.paper_document(base)
            source = base / '整卷 原音.flac'
            run([build.find_tool('ffmpeg'), '-v', 'error', '-i', base/'full.wav', source])
            clip = base/'group.mp3'
            run([build.find_tool('ffmpeg'), '-v', 'error', '-threads', 2, '-ss', 1, '-i', source,
                 '-t', 6, '-map', '0:a:0', '-c:a', 'libmp3lame', '-q:a', 2, clip])
            section = document['sections'][0]
            text = ' '.join(p['text'] for p in section['paragraphs'])
            transcript = base/'timed.json'
            transcript.write_text(json.dumps({'source_audio_sha256':sha256(source),
                                              'segments':[{'start':1.1,'end':6.9,'text':text}]}), encoding='utf-8')
            section.update(audio=clip.name, audio_scope='text', audio_alignment={
                'mode':'machine_checked','boundary':'machine_checked','full_start':1,'full_end':7,
                'transcript_file':transcript.name,'transcript_sha256':sha256(transcript)})
            document['full_audio'] = source.name
            path, ledger = fixture.write_paper(base, document)
            out = base/'lesson'
            with contextlib.redirect_stdout(io.StringIO()):
                build._render(path, out, ledger)
            delivered = json.loads((out/'exam.json').read_text(encoding='utf-8'))
            original = out/delivered['full_audio_source']
            playable = out/delivered['full_audio']
            self.assertEqual(original.read_bytes(), source.read_bytes())
            self.assertEqual(playable.suffix, '.mp3')
            self.assertEqual(inspect(delivered,out)['sections'][0]['status'], 'machine_checked')
            playable.write_bytes(clip.read_bytes())
            self.assertIn('整卷播放录音与转码前的原音不符',inspect(delivered,out)['sections'][0]['reason'])
            original.unlink()
            self.assertIn('转码前的整卷原音',inspect(delivered,out)['sections'][0]['reason'])

    def test_unsupported_audio_fails_clearly_when_tool_missing(self):
        with tempfile.TemporaryDirectory() as t:
            b=Path(t);d=fixture.paper_document(b);(b/'full.ogg').write_bytes((b/'full.wav').read_bytes());d['full_audio']='full.ogg';d['sections'][0]['audio']='full.ogg';src,ledger=fixture.write_paper(b,d)
            with patch.object(build,'find_tool',return_value=None),self.assertRaisesRegex(ValueError,'该录音需要转换为兼容手机的 MP3'):
                build._render(src,b/'out',ledger)
    def test_conversion_error_is_not_hidden(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as t:
            b=Path(t);d=fixture.paper_document(b);(b/'full.ogg').write_bytes((b/'full.wav').read_bytes());d['full_audio']='full.ogg';d['sections'][0]['audio']='full.ogg';src,ledger=fixture.write_paper(b,d)
            with patch.object(build,'find_tool',return_value='ffmpeg'),patch.object(build.subprocess,'run',return_value=SimpleNamespace(returncode=1,stderr=b'bad codec')),self.assertRaisesRegex(ValueError,'兼容音频转换失败：'):
                build._render(src,b/'out',ledger)
