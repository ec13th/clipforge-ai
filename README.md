# ClipForge AI — Setup Guide

## Requirements
- Python 3.10 or higher
- FFmpeg (download from https://ffmpeg.org/download.html)
- A free Groq API key (get one at https://console.groq.com)

---

## Installation (5 Steps)

### Step 1 — Install Python Dependencies
Open a terminal in the project folder and run:
```
pip install -r requirements.txt
```

### Step 2 — Install FFmpeg
1. Download FFmpeg from: https://ffmpeg.org/download.html
2. Extract it and place the `ffmpeg/bin` folder inside the project directory:
   ```
   ClipForge AI/
   └── ffmpeg/
       └── bin/
           ├── ffmpeg.exe
           ├── ffprobe.exe
           └── ffplay.exe
   ```

### Step 3 — Configure Your API Keys
1. Rename `.env.example` to `.env`
2. Open `.env` and fill in your values:
```
GROQ_API_KEY=your_groq_key_here
SECRET_KEY=any_random_secret_string_here

# Optional: Instagram auto-posting
IG_USERNAME=your_instagram_username
IG_PASSWORD=your_instagram_password
```

Get your free Groq API key at: https://console.groq.com

### Step 4 — Run the App
```
python app.py
```

### Step 5 — Open in Browser
Go to: **http://localhost:5000**

---

## How to Use
1. Paste a YouTube URL or upload a video file
2. Adjust settings (number of clips, duration, captions on/off)
3. Click **Generate Viral Clips**
4. Wait 1-3 minutes while AI processes the video
5. Download your clips or click **Post to Insta!**

---

## Features
- AI-powered viral moment detection (Groq / Llama 3)
- Auto-transcription + translation to English (Whisper)
- 9:16 vertical crop with blurred background fill
- Hormozi-style impact captions
- TikTok-style progress bar overlay
- Audio loudness normalization
- Instagram auto-scheduler
- User accounts with credit system
- Rate limiting for security

---

## Customization
- To change the AI model: edit `app.py` line with `model="llama-3.3-70b-versatile"`
- To change caption style: edit the `style` string in `render_clip()` in `app.py`
- To change colors/design: edit `static/style.css`

---

## Deploying Online (Optional)
To make the app accessible publicly, deploy it on:
- **Render** (free tier available): render.com
- **Railway**: railway.app
- **DigitalOcean App Platform**: digitalocean.com

Set your environment variables in the platform's dashboard instead of using the `.env` file.

---

## Support
If you have any issues, check that:
1. FFmpeg is in the correct folder
2. Your Groq API key is valid
3. Python 3.10+ is installed

---
*ClipForge AI — Built with Python, Flask, Groq AI, and FFmpeg*
