"""Validate original media before transfer. No file is rewritten."""
import json
import math
import re
import subprocess

def inspect_source(path):
    probe = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                            '-of', 'json', str(path)], capture_output=True, text=True, timeout=180)
    if probe.returncode:
        raise ValueError('Source media could not be opened')
    data = json.loads(probe.stdout)
    streams = data.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video' and not s.get('disposition', {}).get('attached_pic')), None)
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), None)
    details = data.get('format', {})
    duration = float(details.get('duration') or 0)
    if not math.isfinite(duration) or not 0 < duration <= 180:
        raise ValueError('Source must be 180 seconds or shorter')
    if video is None:
        raise ValueError('Source has no video')
    if audio is None:
        raise ValueError('Source has no audio')
    size = (int(video.get('width') or 0), int(video.get('height') or 0))
    angles = [video.get('tags', {}).get('rotate', 0)] + [s.get('rotation', 0) for s in video.get('side_data_list', [])]
    if any(float(a) % 180 == 90 for a in angles):
        size = size[::-1]
    width, height = size
    if width < 720 or height < 1280 or width >= height:
        raise ValueError('Source does not meet the 720 × 1280 portrait minimum; no upscaling')
    if ('mp4' not in details.get('format_name', '').split(',') or
        details.get('tags', {}).get('major_brand', '').strip() == 'qt' or
        video.get('codec_name') != 'h264' or audio.get('codec_name') != 'aac'):
        raise ValueError('Source must be compatible MP4 (H.264 video and AAC audio); no re-encoding')
    volume = subprocess.run(['ffmpeg', '-nostdin', '-v', 'info', '-i', str(path),
                              '-map', '0:a:0', '-vn', '-af', 'volumedetect', '-f', 'null', '-'],
                             capture_output=True, text=True, timeout=180)
    match = re.search(r'mean_volume: ([-\w.]+) dB', volume.stderr)
    if volume.returncode or not match:
        raise ValueError('Audio level check failed')
    mean = float(match.group(1))
    if not math.isfinite(mean) or mean < -55:
        raise ValueError('Source audio is silent or extremely quiet')
    return {'duration': duration, 'has_audio': True, 'width': width, 'height': height}


def speech_preview(path):
    """Optional local transcription for metadata; never edits or saves the source."""
    from faster_whisper import WhisperModel
    model = WhisperModel('base', device='cpu', compute_type='int8')
    segments, _ = model.transcribe(str(path), task='translate', vad_filter=True,
                                   no_speech_threshold=0.7, condition_on_previous_text=False)
    lines = []
    for seg in segments:
        if seg.no_speech_prob < 0.5 and seg.avg_logprob >= -1.0 and seg.text.strip():
            lines.append(seg.text.strip())
        if sum(map(len, lines)) >= 200:
            break
    return ' '.join(lines)


def post_caption(title, override='', enabled=True, speech=''):
    """Publish caption text only; the source and its audio are never altered."""
    if not enabled:
        return '#Shorts'
    normalize = lambda s: re.sub(r'[<>\s]+', ' ', str(s or '')).strip()[:200]
    inferred, excerpt = normalize(title), normalize(speech)
    line = normalize(override)
    if not line:
        if excerpt:
            line = f'Gameplay clip\n\nSpeech excerpt (auto): {excerpt}'
        else:
            line = inferred if re.search(r'[A-Za-z]{2,}', inferred) else 'Gaming clip'
    return f'{line}\n\n#Shorts'
