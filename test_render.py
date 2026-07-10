import sys, os
sys.path.append('.')
from app import render_clip, match_timestamps, get_job, transcribe

video_path = r"d:\CLIP FORGE\uploads\c7c1e8da.mp4"
words = [{"word": "test", "start": 0.0, "end": 1.0}]
out_path = r"d:\CLIP FORGE\outputs\test_full.mp4"
try:
    print("Calling render_clip...")
    render_clip(video_path, 0.0, 5.0, words, out_path, crop=True, captions=True)
    print("Done")
except Exception as e:
    import traceback
    traceback.print_exc()
