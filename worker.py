import os
import json
import subprocess
import sys
import urllib.request

VIDEO_URL = sys.argv[1]  # URL video langsung (.mp4) atau file lokal
GROQ_KEY = os.environ["GROQ_API_KEY"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]

def run(cmd):
    subprocess.run(cmd, shell=True, check=True)

# 1. Unduh video (gunakan yt-dlp agar mendukung link langsung maupun platform umum)
print("1. Mengunduh video...")
run(f'yt-dlp -f "best[height<=720][ext=mp4]/best" -o "input.mp4" "{VIDEO_URL}"')

# 2. Ekstrak audio ringan untuk transkripsi
print("2. Mengekstrak audio...")
run('ffmpeg -y -i input.mp4 -vn -ar 16000 -ac 1 -b:a 32k audio.mp3')

# 3. Transkripsi via Groq Whisper API
print("3. Memproses transkripsi via Groq...")
curl_cmd = (
    f'curl -s https://api.groq.com/openai/v1/audio/transcriptions '
    f'-H "Authorization: Bearer {GROQ_KEY}" '
    f'-F file="@audio.mp3" '
    f'-F model="whisper-large-v3" '
    f'-F response_format="verbose_json" > transcript.json'
)
run(curl_cmd)

with open("transcript.json", "r") as f:
    transcript = json.load(f)

segments_text = "\n".join(
    [f"[{s['start']:.1f}s - {s['end']:.1f}s] {s['text']}" for s in transcript.get("segments", [])]
)

# 4. Pilih 1 klip terbaik via Gemini API
print("4. Memilih momen terbaik via Gemini...")
prompt = (
    "Dari transkrip berikut, pilih SATU segmen paling menarik berdurasi 30 sampai 55 detik. "
    "Jawab HANYA dalam format JSON tanpa markdown: "
    '{"start": 10.5, "duration": 40.0, "title": "judul_singkat"}\n\n'
    + segments_text[:12000]
)

req = urllib.request.Request(
    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={GEMINI_KEY}",
    data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())

raw_text = res["candidates"][0]["content"]["parts"][0]["text"].strip()
raw_text = raw_text.replace("```json", "").replace("```", "").strip()
clip = json.loads(raw_text)
print("Highlight terpilih:", clip)

# 5. Potong & crop ke 9:16 menggunakan ffmpeg
print("5. Merender klip 9:16...")
start = clip["start"]
duration = clip["duration"]
run(
    f'ffmpeg -y -ss {start} -t {duration} -i input.mp4 '
    f'-vf "crop=ih*9/16:ih" -c:v libx264 -preset fast -crf 24 -c:a aac output_clip.mp4'
)
print("Selesai! File tersimpan di output_clip.mp4")
