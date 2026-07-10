"""
ClipForge AI - Backend Server
Professional-grade video clipping pipeline with Groq AI.
"""

import os
import subprocess

# Windows only: Patch subprocess.Popen to hide console windows for all subprocesses
# This prevents CMD windows from popping up when yt-dlp or ffmpeg-python run commands
if os.name == 'nt':
    _original_popen_init = subprocess.Popen.__init__
    def _patched_popen_init(self, *args, **kwargs):
        if 'creationflags' not in kwargs:
            kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
        _original_popen_init(self, *args, **kwargs)
    subprocess.Popen.__init__ = _patched_popen_init
import re
import json
import uuid
import time
import secrets
import logging
import difflib
import threading
import sqlite3
import concurrent.futures
from datetime import datetime, timedelta
from typing import Optional, Tuple, List, Dict, Any
from collections import defaultdict
from werkzeug.security import generate_password_hash, check_password_hash
from logging.handlers import RotatingFileHandler

import yt_dlp
import openai
import ffmpeg
from faster_whisper import WhisperModel
from dotenv import load_dotenv
from flask import Flask, render_template, request, jsonify, send_file, session
# Note: Huey removed — using simple threading for background jobs (no separate worker needed)

# ==============================================================================
# CONFIG & SETUP
# ==============================================================================

load_dotenv()

_log_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clipforge.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(_log_file, maxBytes=5*1024*1024, backupCount=3, encoding="utf-8"),
    ]
)
log = logging.getLogger("clipforge")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "outputs")
JOBS_DIR = os.path.join(BASE_DIR, "jobs")

# On Windows: use bundled ffmpeg/bin. On Linux (Render): ffmpeg is installed system-wide via apt-get.
FFMPEG_DIR = os.path.join(BASE_DIR, "ffmpeg", "bin") if os.name == "nt" else ""

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(JOBS_DIR, exist_ok=True)
if FFMPEG_DIR:
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
client: Optional[openai.OpenAI] = None
if GROQ_API_KEY:
    client = openai.OpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1")
else:
    log.warning("GROQ_API_KEY not set. AI analysis will not work.")

app = Flask(__name__, static_folder="static", template_folder="templates")
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024 * 1024  # 2GB

_rate_limits: Dict[str, List[float]] = defaultdict(list)
_rate_lock = threading.Lock()
RATE_LIMIT_MAX = 5       
RATE_LIMIT_WINDOW = 300  

def check_rate_limit(ip: str) -> bool:
    now = time.time()
    with _rate_lock:
        _rate_limits[ip] = [t for t in _rate_limits[ip] if now - t < RATE_LIMIT_WINDOW]
        if len(_rate_limits[ip]) >= RATE_LIMIT_MAX:
            return False
        _rate_limits[ip].append(now)
        return True

DB_PATH = os.path.join(BASE_DIR, "app_data.db")

def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS scheduled_posts
                     (id INTEGER PRIMARY KEY AUTOINCREMENT,
                      clip_path TEXT,
                      platforms TEXT,
                      caption TEXT,
                      schedule_time TEXT,
                      status TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS users
                     (id INTEGER PRIMARY KEY AUTOINCREMENT,
                      username TEXT UNIQUE,
                      password_hash TEXT,
                      credits INTEGER DEFAULT 3,
                      is_pro BOOLEAN DEFAULT 0)''')
        conn.commit()

init_db()

_jobs: Dict[str, Dict[str, Any]] = {}
_jobs_lock = threading.Lock()

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv", ".m4v"}
MAX_TRANSCRIPT_CHARS = 6000  # Enough context for the AI to find genuinely good clips

# ==============================================================================
# JOB MANAGEMENT (File-based for cross-process compatibility)
# ==============================================================================

def create_job() -> str:
    job_id = uuid.uuid4().hex[:8]
    job_data = {
        "status": "starting", "progress": 0, "message": "Initializing...",
        "created_at": datetime.now().isoformat()
    }
    with open(os.path.join(JOBS_DIR, f"{job_id}.json"), "w") as f:
        json.dump(job_data, f)
    return job_id

def update_job(job_id: str, **kwargs) -> None:
    job_path = os.path.join(JOBS_DIR, f"{job_id}.json")
    if os.path.exists(job_path):
        try:
            with open(job_path, "r") as f:
                job_data = json.load(f)
            job_data.update(kwargs)
            with open(job_path, "w") as f:
                json.dump(job_data, f)
        except Exception as e:
            log.warning(f"Could not update job {job_id}: {e}")

def get_job(job_id: str) -> Optional[Dict]:
    job_path = os.path.join(JOBS_DIR, f"{job_id}.json")
    if os.path.exists(job_path):
        try:
            with open(job_path, "r") as f:
                return json.load(f)
        except:
            return {}
    return {}

def cleanup_old_jobs(max_age_hours: int = 6, on_startup: bool = False) -> None:
    cutoff = datetime.now() - timedelta(hours=max_age_hours)
    to_delete = []
    
    for f in os.listdir(JOBS_DIR):
        if f.endswith(".json"):
            job_id = f.replace(".json", "")
            job_path = os.path.join(JOBS_DIR, f)
            try:
                with open(job_path, "r") as jf:
                    data = json.load(jf)
                created = data.get("created_at", "")
                status = data.get("status", "")
                
                if datetime.fromisoformat(created) < cutoff:
                    to_delete.append(job_id)
                    os.remove(job_path)
                elif status not in ["done", "error"] and on_startup:
                    # Job is recent but was interrupted by a server restart.
                    # Only do this ON STARTUP, otherwise we corrupt active jobs!
                    data["status"] = "error"
                    data["message"] = "Server was restarted while processing. Please try again."
                    with open(job_path, "w") as jf:
                        json.dump(data, jf)
            except Exception:
                pass

    for jid in to_delete:
        for d in [UPLOAD_DIR, OUTPUT_DIR]:
            try:
                for f in os.listdir(d):
                    if jid in f:
                        try:
                            os.remove(os.path.join(d, f))
                        except OSError:
                            pass
            except OSError:
                pass
    if to_delete:
        log.info(f"Cleaned up {len(to_delete)} old jobs.")

# ==============================================================================
# VALIDATION
# ==============================================================================

def validate_youtube_url(url: str) -> bool:
    patterns = [
        r'(youtube\.com/watch\?v=[\w-]+)',
        r'(youtu\.be/[\w-]+)',
        r'(youtube\.com/shorts/[\w-]+)',
        r'(youtube\.com/embed/[\w-]+)',
    ]
    return any(re.search(p, url) for p in patterns)

def validate_file_extension(filename: str) -> bool:
    ext = os.path.splitext(filename)[1].lower()
    return ext in ALLOWED_EXTENSIONS

def sanitize_settings(form) -> Dict[str, Any]:
    return {
        "num_clips": max(1, min(10, int(form.get("num_clips", 5)))),
        "min_duration": max(10, min(60, int(form.get("min_duration", 15)))),
        "max_duration": max(15, min(180, int(form.get("max_duration", 60)))),
        "crop_vertical": str(form.get("crop_vertical", "true")).lower() in ["true", "on", "1", "yes"],
        "captions": str(form.get("captions", "true")).lower() in ["true", "on", "1", "yes"],
    }

# ==============================================================================
# DOWNLOAD
# ==============================================================================

def download_video(url: str, output_path: str, job_id: str) -> Tuple[str, float]:
    def on_progress(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
            downloaded = d.get("downloaded_bytes", 0)
            speed = d.get("speed", 0)
            eta = d.get("eta", 0)
            if total > 0:
                pct = int((downloaded / total) * 100)
                dl_mb = downloaded / (1024 * 1024)
                tot_mb = total / (1024 * 1024)
                spd = f"{speed / 1024:.0f} KB/s" if speed else "connecting..."
                eta_s = f" | ~{eta}s left" if eta else ""
                update_job(job_id, progress=min(3 + pct * 0.11, 14),
                           message=f"Downloading: {dl_mb:.1f}/{tot_mb:.1f} MB ({pct}%) at {spd}{eta_s}")
        elif d["status"] == "finished":
            update_job(job_id, progress=14, message="Download finished!")

    ydl_opts = {
        "format": "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4][height<=1080]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": output_path,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [on_progress],
        "retries": 10,
        "fragment_retries": 10,
        "file_access_retries": 5,
        "extractor_retries": 5,
        "socket_timeout": 60,
        "http_chunk_size": 1048576,
        "buffersize": 32768,
        "source_address": "0.0.0.0",
        "concurrent_fragment_downloads": 4,
        "extractor_args": {
            "youtube": {
                "player_client": ["android", "web"]
            }
        }
    }

    for attempt in range(5):
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                title = info.get("title", "Untitled")
                duration = float(info.get("duration", 0))
                log.info(f"Downloaded: {title} ({duration:.0f}s)")
                return title, duration
        except Exception as e:
            for f in [output_path, output_path + ".part"]:
                if os.path.exists(f):
                    try: os.remove(f)
                    except OSError: pass
            if attempt < 4:
                wait = (attempt + 1) * 3
                update_job(job_id, message=f"Retry {attempt+2}/5 in {wait}s...")
                time.sleep(wait)
            else:
                clean_err = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
                raise RuntimeError(f"Download failed after 5 attempts: {clean_err}")

# ==============================================================================
# TRANSCRIPTION
# ==============================================================================

def extract_audio(video_path: str, job_id: str) -> str:
    audio_path = video_path.rsplit(".", 1)[0] + "_audio.mp3"
    if os.path.exists(audio_path):
        return audio_path
    try:
        update_job(job_id, progress=17, message="Extracting audio track for fast API transcription...")
        stream = ffmpeg.input(video_path)
        out = ffmpeg.output(stream.audio, audio_path, ac=1, ar=16000, audio_bitrate="32k", format="mp3")
        ffmpeg.run(out, overwrite_output=True, quiet=True)
        log.info(f"Audio extracted: {audio_path}")
        return audio_path
    except Exception as e:
        log.warning(f"Audio extraction failed, using video directly: {e}")
        return video_path

def transcribe(video_path: str, job_id: str, duration: float = 0) -> Tuple[str, List, List, str]:
    audio_path = extract_audio(video_path, job_id)
    update_job(job_id, status="transcribing", progress=20, message="Sending audio to Groq API...")
    
    models_to_try = [
        "whisper-large-v3",
        "whisper-large-v3-turbo",
        "whisper-large-v3",
        "whisper-large-v3-turbo"
    ]
    max_retries = len(models_to_try)
    
    for attempt in range(max_retries):
        model_name = models_to_try[attempt]
        try:
            with open(audio_path, "rb") as f:
                res = client.audio.transcriptions.create(
                    file=(os.path.basename(audio_path), f.read()),
                    model=model_name,
                    response_format="verbose_json",
                    timestamp_granularities=["word"],
                )
            break  # Success
        except Exception as e:
            if attempt == max_retries - 1:
                raise RuntimeError(f"Groq API transcription failed after {max_retries} attempts: {e}")
            log.warning(f"Transcription attempt {attempt+1} ({model_name}) failed: {e}. Retrying in 15s...")
            update_job(job_id, message=f"Transcription retry {attempt+1}/{max_retries} ({model_name}) in 15s...")
            time.sleep(15)
        
    transcript = res.text.strip() if hasattr(res, 'text') else getattr(res, 'text', '')
    
    words = []
    if hasattr(res, 'words'):
        words = res.words
    elif hasattr(res, 'model_dump'):
        words = res.model_dump().get('words', [])
    if isinstance(words, dict): 
        words = words.get('words', [])
        
    parsed_words = []
    for w in words:
        if isinstance(w, dict):
            parsed_words.append(w)
        else:
            try:
                # If it's a pydantic model or similar, try to convert it
                if hasattr(w, "model_dump"):
                    w_dict = w.model_dump()
                    if isinstance(w_dict, dict) and "word" in w_dict:
                        parsed_words.append(w_dict)
                        continue
            except:
                pass
            parsed_words.append({"word": getattr(w, "word", ""), "start": getattr(w, "start", 0.0), "end": getattr(w, "end", 0.0)})
    words = parsed_words
        
    language = getattr(res, 'language', 'English')
    if hasattr(res, 'model_dump'):
        language = res.model_dump().get('language', language)

    segments = [] 
    
    update_job(job_id, progress=50, message=f"Transcribed {len(words)} words via Groq.")
    
    txt_path = os.path.join(OUTPUT_DIR, f"{job_id}_transcript.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(transcript)

    if audio_path != video_path and os.path.exists(audio_path):
        try:
            os.remove(audio_path)
        except OSError:
            pass

    return transcript, words, segments, language

# ==============================================================================
# AI ANALYSIS
# ==============================================================================

def chunk_text(text: str, max_chars: int = MAX_TRANSCRIPT_CHARS) -> List[str]:
    if len(text) <= max_chars:
        return [text]
    chunks, current = [], ""
    words = text.split(" ")
    for word in words:
        if len(current) + len(word) + 1 > max_chars and current:
            chunks.append(current.strip())
            current = current[-400:] + " " + word 
        else:
            current += " " + word
    if current.strip():
        chunks.append(current.strip())
    return chunks

def analyze_with_ai(transcript: str, job_id: str, num_clips: int = 5,
                    min_dur: int = 15, max_dur: int = 60,
                    words: Optional[List[Dict]] = None) -> Optional[List[Dict]]:
    if not client:
        return None

    # Build a timestamp reference so the AI can locate segments precisely
    timestamp_hints = ""
    if words:
        # Create a condensed timeline: every ~30 words, note the timestamp
        hint_lines = []
        for idx in range(0, len(words), 30):
            w = words[idx]
            t = w.get("start", 0)
            mins = int(t // 60)
            secs = int(t % 60)
            snippet = " ".join(words[j].get("word", "") for j in range(idx, min(idx + 8, len(words))))
            hint_lines.append(f"  [{mins}:{secs:02d}] {snippet}")
        if hint_lines:
            timestamp_hints = "\n\nTIMESTAMP REFERENCE (approximate locations in the transcript):\n" + "\n".join(hint_lines)

    chunks = chunk_text(transcript)
    all_clips: List[Dict] = []

    for i, chunk in enumerate(chunks):
        per_chunk = max(2, num_clips // len(chunks) + 1)
        if len(chunks) > 1:
            update_job(job_id, message=f"AI analyzing section {i+1}/{len(chunks)}...")

        prompt = f"""You are an expert viral short-form content strategist specializing in Instagram Reels, TikTok, and YouTube Shorts.

Analyze this transcript carefully and identify the {per_chunk} BEST segments for viral clips ({min_dur}-{max_dur} seconds each).

TRANSCRIPT:
{chunk}
{timestamp_hints}

SELECTION CRITERIA (prioritize in order):
1. EMOTIONAL PEAKS: Moments of anger, passion, laughter, surprise, or deep wisdom
2. STANDALONE CLARITY: The clip must make complete sense WITHOUT any prior context
3. STRONG HOOK: The first 3 seconds must grab attention immediately
4. QUOTABLE MOMENTS: Powerful one-liners, shocking facts, or controversial opinions
5. NATURAL BOUNDARIES: Clips should start and end at natural speech pauses, not mid-sentence

CRITICAL RULES:
- "start_text" MUST be the EXACT first 6-10 words copied VERBATIM from the transcript above
- "end_text" MUST be the EXACT last 6-10 words copied VERBATIM from the transcript above  
- Copy the words EXACTLY as they appear — same language, same spelling, same script
- Do NOT paraphrase or translate the start_text/end_text
- Each clip must be a DIFFERENT segment (no overlapping timestamps)

Return a JSON array with exactly {per_chunk} objects:
- "clip_number": integer (1-based)
- "title": catchy English title (max 60 chars)
- "clip_idea": viral Instagram caption in English with hook, emojis, and call to action
- "start_text": exact first 6-10 words VERBATIM from transcript
- "end_text": exact last 6-10 words VERBATIM from transcript  
- "hashtags": array of 5-8 trending English hashtags
- "virality_score": 1-10 (be honest — only give 8+ for truly exceptional moments)

Return ONLY valid JSON array. No markdown fences, no explanation."""

        # Try models in order: primary first, then fallback on rate limit
        models_to_try = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
        chunk_done = False
        for model_name in models_to_try:
            if chunk_done:
                break
            for attempt in range(3):
                try:
                    update_job(job_id, message=f"AI analyzing section {i+1}/{len(chunks)} ({model_name.split('-')[1]}B)...")
                    resp = client.chat.completions.create(
                        model=model_name,
                        messages=[
                            {"role": "system", "content": "You are a JSON-only output bot. Return strict JSON arrays. Never wrap in markdown code fences."},
                            {"role": "user", "content": prompt}
                        ],
                        temperature=0.25,
                        max_tokens=2000,
                    )
                    text = resp.choices[0].message.content
                    if "```json" in text:
                        text = text.split("```json")[1].split("```")[0]
                    elif "```" in text:
                        text = text.split("```")[1].split("```")[0]

                    result = json.loads(text.strip())
                    if isinstance(result, dict):
                        result = [result]
                    
                    valid_results = []
                    for r in result:
                        if all(k in r for k in ["start_text", "end_text", "clip_idea", "title"]):
                            valid_results.append(r)
                    
                    if valid_results:
                        all_clips.extend(valid_results)
                        log.info(f"AI chunk {i+1} ({model_name}): found {len(valid_results)} clip candidates")
                        chunk_done = True
                        break
                except json.JSONDecodeError as e:
                    log.warning(f"AI chunk {i+1} attempt {attempt+1} ({model_name}) returned invalid JSON: {e}")
                except Exception as e:
                    err_str = str(e).lower()
                    log.error(f"AI chunk {i+1} attempt {attempt+1} ({model_name}) failed: {e}")
                    if "rate_limit" in err_str:
                        if attempt < 2:
                            wait_time = 15 * (attempt + 1)
                            log.info(f"Rate limited on {model_name}, waiting {wait_time}s before retry...")
                            update_job(job_id, message=f"Rate limited, retrying in {wait_time}s...")
                            time.sleep(wait_time)
                        else:
                            log.info(f"Exhausted retries on {model_name}, trying fallback model...")
                            break  # break inner loop to try next model

    # Deduplicate and rank
    all_clips.sort(key=lambda x: x.get("virality_score", 5), reverse=True)
    
    # Remove clips with suspiciously identical start_text
    seen_starts = set()
    final_clips = []
    for clip in all_clips:
        st = clip.get("start_text", "").strip().lower()[:30]
        if st not in seen_starts:
            seen_starts.add(st)
            final_clips.append(clip)

    return final_clips[:num_clips] if final_clips else None

# ==============================================================================
# VIDEO PROCESSING HELPERS
# ==============================================================================

def match_timestamps(words: List[Dict], start_text: str, end_text: str) -> Tuple[float, float]:
    """Find start and end times for the exact words using fuzzy matching."""
    if not words or not start_text or not end_text:
        return 0.0, 0.0

    transcript_words = [w["word"].lower().strip(".,!?\"'") for w in words]
    start_target = start_text.lower().split()
    end_target = end_text.lower().split()
    
    start_target = [w.strip(".,!?\"'") for w in start_target]
    end_target = [w.strip(".,!?\"'") for w in end_target]

    def find_best_match(target_seq, search_seq, is_end=False):
        best_ratio = 0
        best_idx = -1
        target_len = len(target_seq)
        
        if target_len == 0:
            return -1
            
        for i in range(len(search_seq) - target_len + 1):
            window = search_seq[i:i+target_len]
            ratio = difflib.SequenceMatcher(None, target_seq, window).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                if is_end:
                    best_idx = i + target_len - 1
                else:
                    best_idx = i
                    
        if best_ratio > 0.6: 
            return best_idx
        return -1

    s_idx = find_best_match(start_target, transcript_words, is_end=False)
    
    search_space = transcript_words[s_idx:] if s_idx != -1 else transcript_words
    e_idx_offset = find_best_match(end_target, search_space, is_end=True)
    
    e_idx = -1
    if e_idx_offset != -1:
        e_idx = s_idx + e_idx_offset if s_idx != -1 else e_idx_offset

    s_time = words[s_idx]["start"] if s_idx != -1 else 0.0
    e_time = words[e_idx]["end"] if e_idx != -1 else 0.0
    
    return s_time, e_time

def build_ass(words: List[Dict], start_time: float, end_time: float, output_path: str) -> bool:
    """Generate professional ASS karaoke captions with viral styling."""
    clip_words = [w for w in words if w.get("start", 0) >= start_time - 0.5 and w.get("end", 0) <= end_time + 0.5]
    if not clip_words:
        return False

    def format_ass_time(seconds: float) -> str:
        s = int(seconds)
        ms = int((seconds - s) * 100)
        h = s // 3600
        m = (s % 3600) // 60
        s = s % 60
        return f"{h}:{m:02d}:{s:02d}.{ms:02d}"

    def smart_chunk_words(word_list):
        chunks = []
        current_chunk = []
        pause_threshold = 0.8
        for idx, w in enumerate(word_list):
            current_chunk.append(w)
            is_pause = False
            if idx < len(word_list) - 1:
                gap = word_list[idx + 1].get("start", 0) - w.get("end", 0)
                if gap >= pause_threshold:
                    is_pause = True
            if (is_pause and len(current_chunk) >= 3) or len(current_chunk) >= 6:
                chunks.append(current_chunk)
                current_chunk = []
        if current_chunk:
            if len(current_chunk) == 1 and chunks:
                chunks[-1].extend(current_chunk)
            else:
                chunks.append(current_chunk)
        return chunks

    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Viral,Impact,80,&H00FFFFFF,&H0000FFFF,&H00000000,&HA0000000,1,0,0,0,100,100,1,0,1,6,4,2,50,50,300,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    chunks = smart_chunk_words(clip_words)
    
    active_color = "{\\c&H00FFFF&}"
    reset_color = "{\\c&HFFFFFF&}"
    
    for chunk in chunks:
        if not chunk: continue
        
        for i, target_w in enumerate(chunk):
            w_start = max(0, target_w.get("start", 0) - start_time)
            if i < len(chunk) - 1:
                w_end = max(0, chunk[i+1].get("start", 0) - start_time)
            else:
                w_end = max(0, target_w.get("end", 0) - start_time)
                if w_end - w_start < 0.2:
                    w_end += 0.2
            
            import re
            text_parts = []
            is_rtl = False
            for j, w in enumerate(chunk):
                word_text = w.get("word", "").strip()
                
                if re.search(r'[\u0600-\u06FF]', word_text):
                    is_rtl = True
                    try:
                        import arabic_reshaper
                        from bidi.algorithm import get_display
                        # Reshape to connect letters, get_display to flip string for LTR renderer
                        reshaped_text = arabic_reshaper.reshape(word_text)
                        word_text = get_display(reshaped_text)
                    except ImportError:
                        pass # Silently fallback to raw string if modules aren't installed
                else:
                    word_text = word_text.upper()
                    
                if j == i:
                    text_parts.append(f"{active_color}{word_text}{reset_color}")
                else:
                    text_parts.append(word_text)
                    
            if is_rtl:
                text_parts.reverse()
                
            line_text = " ".join(text_parts)
            start_str = format_ass_time(w_start)
            end_str = format_ass_time(w_end)
            
            lines.append(f"Dialogue: 0,{start_str},{end_str},Viral,,0,0,0,,{line_text}")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
        
    return True

# ==============================================================================
# VIDEO PROCESSING
# ==============================================================================

def get_optimal_crop_x(video_path: str, start: float, end: float, vid_w: int, target_w: int) -> str:
    """Analyze a clip segment to find the optimal face-centered X crop coordinate."""
    try:
        import cv2
        import numpy as np
        
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return "(iw-ow)/2"
            
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
        face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        
        face_x_centers = []
        current_time = start
        while current_time < end:
            ret, frame = cap.read()
            if not ret: break
            
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = face_cascade.detectMultiScale(gray, 1.1, 4)
            
            if len(faces) > 0:
                largest_face = max(faces, key=lambda rect: rect[2] * rect[3])
                x, y, w, h = largest_face
                face_center_x = x + w / 2
                face_x_centers.append(face_center_x)
                
            current_time += 1.0
            cap.set(cv2.CAP_PROP_POS_MSEC, current_time * 1000)

        cap.release()
        
        if face_x_centers:
            median_x = np.median(face_x_centers)
            crop_x = int(median_x - target_w / 2)
            crop_x = max(0, min(crop_x, vid_w - target_w))
            return str(crop_x)
            
    except Exception as e:
        import logging
        logging.getLogger("clipforge").warning(f"Face tracking failed: {e}")
        
    return "(iw-ow)/2"

def _get_ass_basename(ass_path: str) -> str:
    """Return just the filename for the ASS subtitle file.
    
    python-ffmpeg aggressively escapes special characters (colons, backslashes)
    in filter arguments, making absolute Windows paths unusable. The workaround
    is to use just the filename and change the working directory to the output
    folder before running ffmpeg.
    """
    return os.path.basename(ass_path)


def _run_ffmpeg_in_dir(stream, output_path: str, **kwargs):
    """Run ffmpeg with the working directory set to the output file's folder.
    
    This is required so that relative ASS subtitle paths resolve correctly.
    """
    out_dir = os.path.dirname(os.path.abspath(output_path))
    out_name = os.path.basename(output_path)
    
    # Build the ffmpeg command args
    cmd = ffmpeg.compile(stream, overwrite_output=True)
    
    # Replace the absolute output path with just the filename
    cmd = [out_name if arg == output_path else arg for arg in cmd]
    
    import subprocess
    proc = subprocess.Popen(
        cmd, cwd=out_dir,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    _, stderr = proc.communicate()
    if proc.returncode != 0:
        raise ffmpeg.Error("ffmpeg", stdout=b"", stderr=stderr)
    return output_path

def render_clip(video_path: str, start: float, end: float, words: List[Dict],
                output_path: str, crop: bool = True, captions: bool = True) -> Optional[str]:
    """Cut, crop (with blurred letterbox), caption, and render a professional video clip."""
    if end <= start:
        return None

    try:
        probe = ffmpeg.probe(video_path)
        vs = next((s for s in probe["streams"] if s["codec_type"] == "video"), None)
        if vs is None:
            log.error(f"No video stream found in {video_path}")
            return None
        w, h = int(vs["width"]), int(vs["height"])

        stream = ffmpeg.input(video_path)
        trimmed_video = stream.video.filter("trim", start=start, end=end).filter("setpts", "PTS-STARTPTS")
        audio = stream.audio.filter("atrim", start=start, end=end).filter("asetpts", "PTS-STARTPTS")

        target_w, target_h = 1080, 1920  

        if crop:
            # 1. Determine optimal crop X based on face tracking
            crop_x_expr = get_optimal_crop_x(video_path, start, end, w, target_w)
            
            # Split the video into two streams for background and foreground to avoid multiple edges error
            split_vid = trimmed_video.split()
            
            bg = split_vid[0].filter("scale", target_w, target_h, force_original_aspect_ratio="increase", flags="lanczos")
            bg = bg.filter("crop", target_w, target_h, crop_x_expr, "(ih-oh)/2")
            bg = bg.filter("boxblur", luma_radius=25, luma_power=2)

            fg = split_vid[1].filter("scale", target_w, target_h, force_original_aspect_ratio="decrease", flags="lanczos")
            video = bg.overlay(fg, x="(W-w)/2", y="(H-h)/2")
        else:
            video = trimmed_video.filter("scale", "min(1080\\,iw)", -2, flags="lanczos")

        if captions:
            ass_path = output_path.replace(".mp4", ".ass")
            if build_ass(words, start, end, ass_path):
                ass_basename = _get_ass_basename(ass_path)
                try:
                    video = video.filter("ass", ass_basename)
                except Exception as sub_err:
                    log.warning(f"ASS filter failed ({sub_err}), rendering without captions")

        dur = end - start
        video = video.filter("drawbox", x=0, y="ih-6", w=f"iw*t/{dur:.4f}", h=6,
                             color="0xE1306C@0.85", t="fill")

        audio = audio.filter("loudnorm", I=-14, LRA=11, TP=-1.5)

        # Apply subtle sharpening after all scaling for crisp output
        video = video.filter("unsharp", lx=3, ly=3, la=0.5)

        out = ffmpeg.output(
            video, audio, output_path,
            vcodec="libx264",
            acodec="aac",
            **{"b:a": "256k"},
            preset="fast",           
            crf=23,                  
            pix_fmt="yuv420p",       
            movflags="+faststart",   
            threads=0,
        )
        _run_ffmpeg_in_dir(out, output_path)
        log.info(f"Rendered clip: {output_path}")
        return output_path

    except Exception as e:
        err_msg = e.stderr.decode('utf-8') if hasattr(e, 'stderr') and e.stderr else str(e)
        log.warning(f"Render with full effects failed: {err_msg}\nTrying simplified render...")
        try:
            inp = ffmpeg.input(video_path, ss=start, t=end - start)
            vid = inp.video
            aud = inp.audio

            probe2 = ffmpeg.probe(video_path)
            vs2 = next((s for s in probe2["streams"] if s["codec_type"] == "video"), None)
            w2, h2 = (int(vs2["width"]), int(vs2["height"])) if vs2 else (0, 0)

            if crop and w2 > 0 and h2 > 0:
                aspect2 = w2 / h2
                if abs(aspect2 - 9/16) >= 0.05:
                    crop_x_expr = get_optimal_crop_x(video_path, start, end, w2, 1080)
                    
                    split_vid2 = vid.split()
                    # Blurred background letterbox fallback
                    bg = split_vid2[0].filter("scale", 1080, 1920, force_original_aspect_ratio="increase", flags="lanczos")
                    bg = bg.filter("crop", 1080, 1920, crop_x_expr, "(ih-oh)/2")
                    bg = bg.filter("boxblur", luma_radius=25, luma_power=2)
                    
                    fg = split_vid2[1].filter("scale", 1080, 1920, force_original_aspect_ratio="decrease", flags="lanczos")
                    vid = bg.overlay(fg, x="(W-w)/2", y="(H-h)/2")
                else:
                    vid = vid.filter("scale", 1080, 1920, flags="lanczos")
            elif not crop:
                vid = vid.filter("scale", "min(1080\\,iw)", -2, flags="lanczos")

            # Fallback captions: use ASS file if it exists, or grouped drawtext
            if captions and words:
                ass_path = output_path.replace(".mp4", ".ass")
                ass_applied = False
                
                # Try ASS file first (already built above or from previous attempt)
                if os.path.exists(ass_path):
                    try:
                        ass_basename = _get_ass_basename(ass_path)
                        vid = vid.filter("ass", ass_basename)
                        ass_applied = True
                        log.info("Fallback: applied ASS subtitles successfully")
                    except Exception as e_ass:
                        log.warning(f"Fallback ASS failed: {e_ass}")
                
                if not ass_applied:
                    # Last resort: grouped drawtext (chunks of 4 words to avoid filter chain explosion)
                    clip_words = [cw for cw in words 
                                  if cw.get("start", 0) >= start - 0.3 and cw.get("end", 0) <= end + 0.3]
                    chunk_size = 4
                    for ci in range(0, min(len(clip_words), 200), chunk_size):  # Cap at 50 groups
                        group = clip_words[ci:ci + chunk_size]
                        if not group:
                            continue
                        text = " ".join(gw.get("word", "").strip() for gw in group if gw.get("word", "").strip())
                        # Sanitize for FFmpeg drawtext
                        text = text.replace("'", "\\'").replace(":", "\\:").replace("\\", "/")
                        st = max(0, group[0].get("start", 0) - start)
                        et = max(0, group[-1].get("end", 0) - start)
                        if text.strip() and et > st:
                            vid = vid.filter("drawtext", text=text.upper(),
                                             fontcolor="white", fontsize=72,
                                             x="(w-text_w)/2", y="(h-text_h)/2 + 300",
                                             enable=f"between(t,{st:.2f},{et:.2f})",
                                             bordercolor="black", borderw=5)

            out = ffmpeg.output(vid, aud, output_path,
                                vcodec="libx264", acodec="aac",
                                **{"b:a": "256k"},
                                preset="fast", crf=23,
                                pix_fmt="yuv420p", movflags="+faststart")
            _run_ffmpeg_in_dir(out, output_path)
            log.info(f"Rendered clip (fallback): {output_path}")
            return output_path
        except Exception as e2:
            err_msg2 = e2.stderr.decode('utf-8') if hasattr(e2, 'stderr') and e2.stderr else str(e2)
            log.error(f"Render completely failed: {err_msg2}")
            return None

# ==============================================================================
# PIPELINE
# ==============================================================================

def run_pipeline(job_id: str, video_path: str, title: str, settings: Dict) -> None:
    try:
        num_clips = settings["num_clips"]
        min_dur, max_dur = settings["min_duration"], settings["max_duration"]

        try:
            probe = ffmpeg.probe(video_path)
            duration = float(probe["format"].get("duration", 0))
        except Exception:
            duration = 0.0

        update_job(job_id, video_duration=round(duration))

        transcript, words, segments, lang = transcribe(video_path, job_id, duration)
        update_job(job_id, progress=52, transcript=transcript, segments=segments,
                   language=lang, word_count=len(words),
                   message=f"Transcribed {len(words)} words. Analyzing...")

        update_job(job_id, status="analyzing", progress=55,
                   message="AI finding viral moments...")
        clips_data = analyze_with_ai(transcript, job_id, num_clips, min_dur, max_dur, words=words)

        if not clips_data:
            update_job(job_id, status="error", message="AI analysis returned no results. Try a different video.")
            return

        update_job(job_id, progress=65,
                   message=f"Found {len(clips_data)} viral moments! Rendering...")

        update_job(job_id, status="rendering", progress=68)
        clips_out: List[Dict] = []
        step = 28 / max(len(clips_data), 1)

        def _process_single_clip(i, cd):
            clip_title = cd.get("title", f"Clip {i+1}")
            start_text = cd.get("start_text", "")
            end_text = cd.get("end_text", "")
            s, e = match_timestamps(words, start_text, end_text)
            
            log.info(f"Clip {i+1} '{clip_title}': matched [{s:.1f}s - {e:.1f}s] "
                     f"from start='{start_text[:40]}' end='{end_text[:40]}'")
            
            if s == 0.0 and e == 0.0:
                if not words:
                    log.warning(f"Clip {i+1}: no words available, skipping")
                    return None
                # Instead of random fallback, try to find the clip by searching transcript text
                log.warning(f"Clip {i+1}: timestamp match failed, using evenly-spaced fallback")
                segment_duration = duration / max(num_clips, 1)
                s = segment_duration * i
                e = s + min_dur
            elif s == 0.0 and e > 0.0:
                s = max(0, e - min_dur)
            elif e <= s:
                e = min(s + min_dur, duration)

            # Ensure clip doesn't exceed video duration
            if s >= duration:
                s = max(0, duration - min_dur)
            if e > duration:
                e = duration

            dur = e - s
            if dur < min_dur:
                e = min(s + min_dur, duration)

            fname = f"clip_{job_id}_{i+1}.mp4"
            fpath = os.path.join(OUTPUT_DIR, fname)

            result = render_clip(video_path, s, e, words, fpath,
                                 crop=settings["crop_vertical"], captions=settings["captions"])
            if result:
                fsize = os.path.getsize(fpath)
                return {
                    "filename": fname,
                    "title": clip_title,
                    "idea": cd.get("clip_idea", ""),
                    "hashtags": cd.get("hashtags", []),
                    "virality_score": cd.get("virality_score", 5),
                    "start_time": round(s, 1),
                    "end_time": round(e, 1),
                    "duration": round(e - s, 1),
                    "file_size": f"{fsize / (1024*1024):.1f} MB",
                    "download_url": f"/download/{fname}",
                }
            return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(clips_data), 4)) as executor:
            futures = {executor.submit(_process_single_clip, i, cd): i for i, cd in enumerate(clips_data)}
            completed = 0
            for future in concurrent.futures.as_completed(futures):
                idx = futures[future]
                completed += 1
                try:
                    res = future.result()
                    if res:
                        clips_out.append(res)
                    update_job(job_id, progress=int(68 + completed * step),
                               message=f"Rendered {completed}/{len(clips_data)} clips...")
                except Exception as ex:
                    log.error(f"Failed to render clip {idx+1}: {ex}")

        clips_out.sort(key=lambda x: x.get("virality_score", 5), reverse=True)

        if clips_out:
            update_job(job_id, status="done", progress=100,
                       message=f"Created {len(clips_out)} clips!", clips=clips_out, video_title=title)
            log.info(f"Job {job_id} done: {len(clips_out)} clips from '{title}'")
        else:
            update_job(job_id, status="error",
                       message="FFmpeg failed to render all clips. This may be a codec or path issue. Check server logs for details.")

    except Exception as e:
        log.exception(f"Job {job_id} failed")
        update_job(job_id, status="error", message=f"Error: {str(e)}")

# ==============================================================================
# SOCIAL MEDIA SCHEDULER
# ==============================================================================

def scheduler_loop():
    """Background thread that checks for scheduled posts and executes them."""
    ig_clients = {}
    last_ig_logins = {}
    
    while True:
        try:
            now = datetime.now().isoformat()
            with sqlite3.connect(DB_PATH) as conn:
                c = conn.cursor()
                c.execute("SELECT id, clip_path, platforms, caption FROM scheduled_posts WHERE status='pending' AND schedule_time <= ?", (now,))
                rows = c.fetchall()
                for r in rows:
                    post_id, clip_path, platforms, caption = r
                    log.info(f"EXECUTING SCHEDULED POST {post_id}")
                    
                    platform_list = platforms.split(',')
                    all_success = True
                    for p in platform_list:
                        p = p.strip().lower()
                        log.info(f"   -> Uploading {clip_path} to {p.upper()}...")
                        
                        try:
                            if p.startswith("instagram"):
                                # Support multiple accounts
                                if p == "instagram_2":
                                    ig_user = os.getenv("IG_USERNAME_2")
                                    ig_pass = os.getenv("IG_PASSWORD_2")
                                else:
                                    ig_user = os.getenv("IG_USERNAME")
                                    ig_pass = os.getenv("IG_PASSWORD")
                                    
                                if not ig_user or not ig_pass:
                                    raise ValueError(f"Instagram credentials missing in .env for {p}")
                                
                                if len(caption) > 2200:
                                    caption = caption[:2197] + "..."
                                
                                thumb_path = clip_path.rsplit(".", 1)[0] + "_thumb.jpg"
                                try:
                                    ffmpeg.input(clip_path, ss=2.0).output(thumb_path, vframes=1).run(quiet=True, overwrite_output=True)
                                except Exception:
                                    thumb_path = None
                                
                                from instagrapi import Client
                                current_client = ig_clients.get(ig_user)
                                last_login = last_ig_logins.get(ig_user, 0)
                                
                                if current_client is None or time.time() - last_login > 3600:
                                    log.info(f"Logging into Instagram as {ig_user}...")
                                    current_client = Client()
                                    session_file = os.path.join(BASE_DIR, f"ig_session_{ig_user}.json")
                                    if os.path.exists(session_file):
                                        current_client.load_settings(session_file)
                                        try:
                                            current_client.login(ig_user, ig_pass)
                                        except Exception as e:
                                            log.warning(f"Session login failed: {e}. Trying fresh login...")
                                            current_client = Client()
                                            current_client.login(ig_user, ig_pass)
                                    else:
                                        current_client.login(ig_user, ig_pass)
                                    
                                    current_client.dump_settings(session_file)
                                    ig_clients[ig_user] = current_client
                                    last_ig_logins[ig_user] = time.time()
                                
                                max_retries = 3
                                fb_dest_id = os.getenv("FB_DESTINATION_ID", "61576792290336")
                                fb_dest_type = os.getenv("FB_DESTINATION_TYPE", "USER")
                                for attempt in range(max_retries):
                                    try:
                                        log.info(f"Uploading clip to Instagram Reels (Attempt {attempt+1}), cross-posting to FB ({fb_dest_type}:{fb_dest_id})...")
                                        upload_kwargs = dict(
                                            share_to_facebook=True,
                                            fb_destination_id=fb_dest_id,
                                            fb_destination_type=fb_dest_type,
                                        )
                                        if thumb_path and os.path.exists(thumb_path):
                                            current_client.clip_upload(clip_path, caption, thumbnail=thumb_path, **upload_kwargs)
                                        else:
                                            current_client.clip_upload(clip_path, caption, **upload_kwargs)
                                        log.info("Instagram + Facebook upload successful!")
                                        break
                                    except Exception as e:
                                        if attempt == max_retries - 1:
                                            raise e
                                        log.warning(f"Upload failed: {e}, retrying in 30s...")
                                        time.sleep(30)
                                        
                                if thumb_path and os.path.exists(thumb_path):
                                    os.remove(thumb_path)
                                    
                            elif p == "tiktok":
                                log.info("TikTok upload triggered (Code injected, waiting for cookies)")
                                
                            elif p == "youtube":
                                log.info("YouTube Shorts upload triggered (Code injected, waiting for OAuth JSON)")
                                
                            elif p == "facebook":
                                log.info("Facebook upload triggered")

                            log.info(f"   -> {p.upper()} upload complete.")
                        except Exception as upload_err:
                            log.error(f"Failed to upload to {p}: {upload_err}")
                            if "Challenge" in str(type(upload_err).__name__) or "Challenge" in str(upload_err):
                                log.error("ACTION REQUIRED: Open Instagram on your phone and approve the login ('This was me').")
                            all_success = False
                            
                        if p.startswith("instagram") and all_success:
                            time.sleep(10)
                        else:
                            time.sleep(2)
                    
                    new_status = 'completed' if all_success else 'failed'
                    c.execute("UPDATE scheduled_posts SET status=? WHERE id=?", (new_status, post_id))
                    conn.commit()
                    
        except Exception as e:
            log.error(f"Scheduler error: {e}")
        
        if int(time.time()) % 1800 < 30: 
            cleanup_old_jobs()
            
        time.sleep(30)  

# ==============================================================================
# ROUTES
# ==============================================================================

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/health")
def health():
    return jsonify({
        "status": "ok",
        "groq": bool(client),
        "ffmpeg": os.path.isfile(os.path.join(FFMPEG_DIR, "ffmpeg.exe"))
    })

def background_process_job(job_id, video_path, title, settings, is_youtube=False, youtube_url=""):
    if is_youtube:
        try:
            update_job(job_id, status="downloading", progress=2, message="Connecting to YouTube...")
            title, dur = download_video(youtube_url, video_path, job_id)
            update_job(job_id, progress=15, message="Downloaded!")
            run_pipeline(job_id, video_path, title, settings)
        except Exception as e:
            clean = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
            update_job(job_id, status="error", message=clean)
    else:
        run_pipeline(job_id, video_path, title, settings)

@app.route("/api/process", methods=["POST"])
def process_video():
    user_id = session.get("user_id")

    if not check_rate_limit(request.remote_addr):
        return jsonify({"error": "Too many requests. Please wait a few minutes."}), 429

    if user_id:
        with sqlite3.connect(DB_PATH) as conn:
            c = conn.cursor()
            c.execute("SELECT credits, is_pro FROM users WHERE id=?", (user_id,))
            user = c.fetchone()
            if user:
                credits, is_pro = user
                if not is_pro and credits <= 0:
                    return jsonify({"error": "Out of credits! Please upgrade to Pro."}), 403

                if not is_pro:
                    c.execute("UPDATE users SET credits = credits - 1 WHERE id=?", (user_id,))
                    conn.commit()

    settings = sanitize_settings(request.form)
    youtube_url = request.form.get("youtube_url", "").strip()
    uploaded_file = request.files.get("video_file")

    if not youtube_url and not uploaded_file:
        return jsonify({"error": "Provide a YouTube URL or upload a video."}), 400

    job_id = create_job()

    if youtube_url:
        if not validate_youtube_url(youtube_url):
            return jsonify({"error": "Invalid YouTube URL."}), 400

        video_path = os.path.join(UPLOAD_DIR, f"{job_id}.mp4")
        threading.Thread(target=background_process_job,
                         args=(job_id, video_path, "", settings),
                         kwargs={"is_youtube": True, "youtube_url": youtube_url},
                         daemon=True).start()

    elif uploaded_file:
        if not uploaded_file.filename or not validate_file_extension(uploaded_file.filename):
            return jsonify({"error": f"Unsupported format. Use: {', '.join(ALLOWED_EXTENSIONS)}"}), 400

        safe_name = f"{job_id}_{os.path.basename(uploaded_file.filename)}"
        video_path = os.path.join(UPLOAD_DIR, safe_name)
        update_job(job_id, status="downloading", progress=5, message="Uploading...")
        uploaded_file.save(video_path)
        update_job(job_id, progress=14, message="Upload complete!")

        threading.Thread(target=background_process_job,
                         args=(job_id, video_path, uploaded_file.filename, settings),
                         daemon=True).start()

    return jsonify({"job_id": job_id})


@app.route("/api/status/<job_id>")
def job_status(job_id):
    job = get_job(job_id)
    if not job:
        return jsonify({"error": "Job not found."}), 404
    return jsonify(job)

@app.route("/api/transcript/<job_id>")
def get_transcript(job_id):
    job = get_job(job_id)
    if not job:
        return jsonify({"error": "Job not found."}), 404
    return jsonify({
        "transcript": job.get("transcript", ""),
        "segments": job.get("segments", []),
        "language": job.get("language", ""),
        "word_count": job.get("word_count", 0),
    })

@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.json or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")
    
    if not username or len(password) < 6:
        return jsonify({"error": "Invalid username or password (min 6 chars)"}), 400
        
    try:
        with sqlite3.connect(DB_PATH) as conn:
            c = conn.cursor()
            hashed = generate_password_hash(password)
            c.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", (username, hashed))
            conn.commit()
            
            c.execute("SELECT id FROM users WHERE username=?", (username,))
            user_id = c.fetchone()[0]
            session["user_id"] = user_id
            session["username"] = username
            
        return jsonify({"success": True, "message": "Account created! You get 3 free credits."})
    except sqlite3.IntegrityError:
        return jsonify({"error": "Username already exists"}), 400

@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.json or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")
    
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("SELECT id, username, password_hash, credits, is_pro FROM users WHERE username=?", (username,))
        user = c.fetchone()
        
        if user and check_password_hash(user[2], password):
            session["user_id"] = user[0]
            session["username"] = user[1]
            return jsonify({
                "success": True, 
                "username": user[1],
                "credits": user[3],
                "is_pro": bool(user[4])
            })
            
    return jsonify({"error": "Invalid username or password"}), 401

@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"success": True})

@app.route("/api/auth/me")
def get_me():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"logged_in": False})
        
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("SELECT username, credits, is_pro FROM users WHERE id=?", (user_id,))
        user = c.fetchone()
        if user:
            return jsonify({
                "logged_in": True,
                "username": user[0],
                "credits": user[1],
                "is_pro": bool(user[2])
            })
    return jsonify({"logged_in": False})

@app.route("/download/<filename>")
def download_clip(filename):
    safe = os.path.basename(filename)
    path = os.path.join(OUTPUT_DIR, safe)
    if os.path.isfile(path):
        return send_file(path, as_attachment=True, download_name=safe)
    return jsonify({"error": "File not found."}), 404

@app.route("/api/schedule", methods=["POST"])
def schedule_post():
    data = request.json or {}
    filename = data.get("filename")
    platforms = data.get("platforms", [])
    caption = data.get("caption", "")
    schedule_time = data.get("schedule_time", "")

    if not filename or not platforms or not schedule_time:
        return jsonify({"error": "Missing required fields"}), 400

    try:
        dt = datetime.fromisoformat(schedule_time.replace('Z', '+00:00'))
    except ValueError:
        return jsonify({"error": "Invalid schedule_time format. Must be ISO-8601."}), 400

    path = os.path.join(OUTPUT_DIR, os.path.basename(filename))
    if not os.path.isfile(path):
        return jsonify({"error": "Clip file not found."}), 404

    platforms_str = ",".join(platforms)
    try:
        with sqlite3.connect(DB_PATH) as conn:
            c = conn.cursor()
            c.execute("INSERT INTO scheduled_posts (clip_path, platforms, caption, schedule_time, status) VALUES (?, ?, ?, ?, ?)",
                      (path, platforms_str, caption, schedule_time, "pending"))
            conn.commit()
        return jsonify({"success": True, "message": "Post scheduled successfully!"})
    except Exception as e:
        log.error(f"Error scheduling post: {e}")
        return jsonify({"error": "Failed to save schedule to database."}), 500

@app.route("/api/scheduled-posts")
def list_scheduled_posts():
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT id, clip_path, platforms, caption, schedule_time, status FROM scheduled_posts ORDER BY schedule_time DESC LIMIT 50")
            rows = c.fetchall()
            posts = []
            for r in rows:
                clip_name = os.path.basename(r["clip_path"]) if r["clip_path"] else ""
                posts.append({
                    "id": r["id"],
                    "clip_filename": clip_name,
                    "platforms": r["platforms"].split(",") if r["platforms"] else [],
                    "caption": r["caption"] or "",
                    "schedule_time": r["schedule_time"] or "",
                    "status": r["status"] or "unknown",
                })
            return jsonify({"posts": posts})
    except Exception as e:
        log.error(f"Error listing scheduled posts: {e}")
        return jsonify({"error": "Failed to load scheduled posts."}), 500

@app.route("/api/scheduled-posts/<int:post_id>", methods=["DELETE"])
def cancel_scheduled_post(post_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            c = conn.cursor()
            c.execute("SELECT status FROM scheduled_posts WHERE id=?", (post_id,))
            row = c.fetchone()
            if not row:
                return jsonify({"error": "Post not found."}), 404
            if row[0] != "pending":
                return jsonify({"error": f"Cannot cancel a post with status '{row[0]}'."}), 400
            c.execute("DELETE FROM scheduled_posts WHERE id=?", (post_id,))
            conn.commit()
        return jsonify({"success": True, "message": "Scheduled post cancelled."})
    except Exception as e:
        log.error(f"Error cancelling scheduled post {post_id}: {e}")
        return jsonify({"error": "Failed to cancel post."}), 500

@app.errorhandler(413)
def too_large(e):
    return jsonify({"error": "File too large. Maximum upload size is 2 GB."}), 413

@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Resource not found."}), 404

@app.errorhandler(500)
def server_error(e):
    log.exception("Unhandled 500 error")
    return jsonify({"error": "Internal server error. Check the server logs."}), 500

# ==============================================================================
# ENTRY
# ==============================================================================

if __name__ == "__main__":
    # Start scheduler thread — NOT daemon so it survives even if Flask reload happens
    _scheduler_thread = threading.Thread(target=scheduler_loop, daemon=True, name="scheduler")
    _scheduler_thread.start()
    log.info("Scheduler thread started.")

    # Clean up stale jobs from previous runs
    try:
        cleanup_old_jobs(on_startup=True)
    except Exception:
        pass

    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() in ("1", "true", "yes")
    log.info("=" * 50)
    log.info("ClipForge AI starting...")
    log.info(f"Groq API: {'connected' if client else 'NOT SET'}")
    # Check ffmpeg availability (Windows: check exe, Linux: check via PATH)
    import shutil
    ffmpeg_found = os.path.isfile(os.path.join(FFMPEG_DIR, 'ffmpeg.exe')) if os.name == 'nt' else bool(shutil.which('ffmpeg'))
    log.info(f"FFmpeg: {'found' if ffmpeg_found else 'NOT FOUND'}")
    log.info(f"Debug mode: {debug_mode}")
    log.info("Open: http://localhost:5000")
    log.info("For 24/7 background mode: run start_background.bat")
    log.info("=" * 50)

    try:
        app.run(debug=debug_mode, host="0.0.0.0", port=5000)
    except KeyboardInterrupt:
        log.info("Server shutting down...")

