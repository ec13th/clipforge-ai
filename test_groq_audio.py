import os
from dotenv import load_dotenv
import openai

load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not GROQ_API_KEY:
    print("No GROQ_API_KEY found.")
    exit(1)

client = openai.OpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1")

# Create a tiny 1-second silent audio file for testing
import wave
import struct

audio_path = "test_audio.wav"
with wave.open(audio_path, "w") as f:
    f.setnchannels(1)
    f.setsampwidth(2)
    f.setframerate(16000)
    for _ in range(16000):
        f.writeframes(struct.pack('<h', 0))

try:
    with open(audio_path, "rb") as f:
        res = client.audio.transcriptions.create(
            file=("test_audio.wav", f.read()),
            model="whisper-large-v3",
            response_format="verbose_json",
            timestamp_granularities=["word"]
        )
    print("Success!")
    print(res.model_dump() if hasattr(res, 'model_dump') else res)
except Exception as e:
    print(f"Failed: {e}")
finally:
    if os.path.exists(audio_path):
        os.remove(audio_path)
