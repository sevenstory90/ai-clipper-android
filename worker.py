import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

VIDEO_URL = sys.argv[1]
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

if not GROQ_KEY or not GEMINI_KEY:
    raise RuntimeError("GROQ_API_KEY atau GEMINI_API_KEY kosong di GitHub Secrets.")

def run(cmd, check=True):
    print(f"$ {cmd}")
    res = subprocess.run(cmd, shell=True, text=True, capture_output=True)
    if res.stdout:
        print(res.stdout[-1000:])
    if res.stderr:
        print(res.stderr[-1500:])
    if check and res.returncode != 0:
        raise RuntimeError(f"Command gagal (code {res.returncode}): {cmd}")
    return res

# 1. Unduh video (coba curl dulu untuk URL .mp4 langsung, fallback ke yt-dlp)
print("1. Mengunduh video...")
dl = run(f'curl -fSL --max-time 180 -A "Mozilla/5.0" "{VIDEO_URL}" -o input.mp4', check=False)
if dl.returncode != 0 or not os.path.exists("input.mp4") or os.path.getsize("input.mp4") < 10000:
    run(f'yt-dlp --no-check-certificates -f "mp4/best" -o "input.mp4" "{VIDEO_URL}"')

# Cek durasi asli video via ffprobe
probe = run(
    'ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 input.mp4'
)
total_dur = float(probe.stdout.strip() or "15.0")
print(f"Durasi video: {total_dur:.2f}s")

# 2. Ekstrak audio
print("2. Mengekstrak audio...")
run('ffmpeg -y -i input.mp4 -vn -ar 16000 -ac 1 -b:a 32k audio.mp3')

# 3. Transkripsi via Groq Whisper
print("3. Transkripsi via Groq...")
run(
    f'curl -sfS https://api.groq.com/openai/v1/audio/transcriptions '
    f'-H "Authorization: Bearer {GROQ_KEY}" '
    f'-F file="@audio.mp3" '
    f'-F model="whisper-large-v3" '
    f'-F response_format="verbose_json" -o transcript.json'
)

with open("transcript.json", "r", encoding="utf-8") as f:
    transcript = json.load(f)

segments_text = "\n".join(
    f"[{s.get('start', 0):.1f}s - {s.get('end', 0):.1f}s] {s.get('text', '')}"
    for s in transcript.get("segments", [])
)

# 4. Pilih segmen via Gemini (dengan fallback aman)
start = 0.0
duration = min(15.0, max(3.0, total_dur))

try:
    print("4. Memilih highlight via Gemini...")
    prompt = (
        f"Durasi total video {total_dur:.1f} detik. Pilih 1 segmen paling menarik "
        f"dengan durasi maksimal {min(45.0, total_dur):.1f} detik. "
        'Balas HANYA JSON: {"start": 0.0, "duration": 10.0}\n\n'
        + (segments_text[:8000] or "Tidak ada dialog, ambil bagian awal.")
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={GEMINI_KEY}"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    text = payload["candidates"][0]["content"]["parts"][0]["text"]
    match = re.search(r"\{.*?\}", text, re.S)
    if match:
        parsed = json.loads(match.group(0))
        start = max(0.0, min(float(parsed.get("start", 0.0)), max(0.0, total_dur - 2.0)))
        max_avail = max(1.0, total_dur - start)
        duration = max(1.0, min(float(parsed.get("duration", duration)), max_avail))
except (urllib.error.URLError, KeyError, ValueError, json.JSONDecodeError) as e:
    print(f"Peringatan Gemini/JSON ({e}), pakai rentang fallback.")

# 5. Render 9:16 dengan dimensi genap (aman untuk libx264)
print(f"5. Merender klip ({start:.2f}s, durasi {duration:.2f}s)...")
vf = "crop=min(iw\\,ih*9/16):ih,scale=trunc(oh*9/16/2)*2:trunc(ih/2)*2"
run(
    f'ffmpeg -y -ss {start:.2f} -t {duration:.2f} -i input.mp4 '
    f'-vf "{vf}" -c:v libx264 -preset veryfast -crf 24 -c:a aac -movflags +faststart output_clip.mp4'
)
print("Selesai! output_clip.mp4 siap diupload.")
