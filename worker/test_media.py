import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from media import inspect_source, post_caption

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg is not installed')
class OriginalMediaTests(unittest.TestCase):
    def make_video(self, root, width, height, audio='sine', codec='libx264'):
        path = Path(root) / 'sample.mp4'
        source = ['-f', 'lavfi', '-i', 'sine=frequency=1000'] if audio == 'sine' else ['-f', 'lavfi', '-i', 'anullsrc'] if audio == 'silent' else []
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i',f'color=c=blue:s={width}x{height}:r=10',
                        *source,'-t','0.5','-c:v',codec,'-c:a','aac', str(path)], check=True)
        return path

    def test_gate_passes_original_bytes_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_video(tmp, 720, 1280)
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(inspect_source(path)['height'], 1280)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
            self.assertEqual(len(list(Path(tmp).iterdir())), 1)

    def test_low_resolution_silent_and_no_audio_are_rejected(self):
        for w,h,a,expected in [(360,640,'sine','portrait minimum'),(720,1280,'silent','silent'),(720,1280,'none','no audio')]:
            with self.subTest(a=a, width=w), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(ValueError, expected):
                    inspect_source(self.make_video(tmp,w,h,a))

class CaptionTests(unittest.TestCase):
    def test_caption_does_not_require_video_edits(self):
        self.assertEqual(post_caption('Cliffside run'),'Cliffside run\n\n#Shorts')
        self.assertEqual(post_caption('123456'),'Gaming clip\n\n#Shorts')
        self.assertEqual(post_caption('title','Review this'), 'Review this\n\n#Shorts')
        self.assertEqual(post_caption('title', enabled=False), '#Shorts')
        self.assertIn('Speech excerpt (auto): That was close', post_caption('12345', speech='That was close'))
        self.assertEqual(post_caption('title', 'Owner override', speech='Not this'), 'Owner override\n\n#Shorts')
