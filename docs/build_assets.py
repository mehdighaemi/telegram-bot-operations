#!/usr/bin/env python3
"""Architecture diagram (PNG+SVG), cover, animated narrated demo video.

Demo: English TTS (synthetic voice via platform tts CLI), burned captions + SRT,
loudness normalized to -14 LUFS (ffmpeg loudnorm, measured after build).
This is an animated explainer, not a screen recording.
Requires: Pillow, ffmpeg, a TTS CLI via $TTS_CLI (default `tts`).
"""
import asyncio, json, math, os, pathlib, subprocess, sys, textwrap
from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
W, H = 1280, 720
BG = (11, 18, 32); PANEL = (19, 30, 51); PANEL2 = (24, 39, 66)
TEAL = (45, 212, 191); CYAN = (56, 189, 248); AMBER = (251, 191, 36)
RED = (248, 113, 113); GREEN = (74, 222, 128); TEXT = (241, 245, 249)
MUTED = (148, 163, 184)
FB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def font(size, bold=False):
    return ImageFont.truetype(FB if bold else FR, size)


def rr(d, box, r, fill, outline=None, width=2):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def center(d, cx, y, text, f, fill=TEXT):
    w = d.textlength(text, font=f)
    d.text((cx - w / 2, y), text, font=f, fill=fill)


def wrap_center(d, cx, y, text, f, fill, width_chars=86, lh=26):
    for line in textwrap.wrap(text, width_chars):
        center(d, cx, y, line, f, fill); y += lh
    return y


def bg_img():
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img, "RGBA")
    for x in range(0, W, 64):
        d.line([(x, 0), (x, H)], fill=(255, 255, 255, 10))
    for y in range(0, H, 64):
        d.line([(0, y), (W, y)], fill=(255, 255, 255, 10))
    d.ellipse([-220, -260, 420, 380], fill=(45, 212, 191, 26))
    d.ellipse([980, 420, 1500, 940], fill=(56, 189, 248, 22))
    return img


def header(d, kicker, title):
    d.text((64, 44), kicker, font=font(19, True), fill=TEAL)
    d.text((64, 74), title, font=font(44, True), fill=TEXT)
    d.line([(64, 140), (180, 140)], fill=TEAL, width=5)


PIPELINE = [("SCHEDULE", "start / follow-up"), ("COPY", "to supervisor"), ("HEARTBEAT", "1-min polls"),
            ("HEALTH", "missed jobs"), ("ALERT", "escalation"), ("BACKUP", "checksum")]


def pipeline(d, progress=1.0, y=566):
    x0, x1 = 90, 1190
    n = len(PIPELINE)
    d.line([(x0, y + 34), (x1, y + 34)], fill=(71, 85, 105), width=4)
    px = x0 + (x1 - x0) * min(progress, 1.0)
    d.line([(x0, y + 34), (px, y + 34)], fill=TEAL, width=4)
    for i, (a, b) in enumerate(PIPELINE):
        cx = x0 + (x1 - x0) * i / (n - 1)
        active = progress >= i / (n - 1) - 0.01
        rr(d, [cx - 78, y, cx + 78, y + 68], 14,
           PANEL2 if active else PANEL, TEAL if active else (71, 85, 105), 2)
        center(d, cx, y + 10, a, font(18, True), TEXT if active else MUTED)
        center(d, cx, y + 36, b, font(15), TEAL if active else MUTED)
    d.ellipse([px - 11, y + 23, px + 11, y + 45], fill=AMBER,
              outline=(255, 255, 255), width=3)


def card(d, box, title, lines, accent=TEAL, title_size=21, body=18):
    rr(d, box, 18, PANEL, accent, 2)
    d.text((box[0] + 26, box[1] + 20), title, font=font(title_size, True), fill=TEXT)
    y = box[1] + 62
    for ln in lines:
        d.text((box[0] + 26, y), ln, font=font(body), fill=MUTED)
        y += body + 8


BOXES = [
    (64, 190, 300, 330, "1  SCHEDULE", ["Scheduled start message", "Scheduled follow-up", "Nightly digest"], CYAN),
    (340, 190, 576, 330, "2  ALLOWLIST", ["Exactly 2 users", "Primary + supervisor", "Strangers ignored"], TEAL),
    (616, 190, 852, 330, "3  COPY", ["Every outgoing msg", "Missing copy = signal", "Agreed by both users"], TEAL),
    (892, 190, 1216, 330, "4  HEARTBEAT", ["Written every poll", "Stale over 180 s", "Clock-skew warning"], AMBER),
    (340, 380, 576, 520, "5  HEALTH", ["Missed/late/dup", "15-min grace window", "getMe + token env"], GREEN),
    (616, 380, 852, 520, "6  ALERTS", ["Dedupe + cooldown", "L2 60 min, L3 4 h", "Recovery notice"], CYAN),
    (892, 380, 1216, 520, "BACKUP / RESTORE", ["SHA-256 manifest", "Token never backed up", "Monthly restore drill"], AMBER),
]


def diagram():
    img = bg_img(); d = ImageDraw.Draw(img, "RGBA")
    header(d, "TELEGRAM BOT OPERATIONS", "Architecture: watched, not just installed")
    for x0, y0, x1, y1, t, lines, acc in BOXES:
        card(d, [x0, y0, x1, y1], t, lines, acc)

    def arrow(x0, y0, x1, y1):
        d.line([(x0, y0), (x1, y1)], fill=TEAL, width=4)
        d.polygon([(x1, y1), (x1 - 12, y1 - 7), (x1 - 12, y1 + 7)], fill=TEAL)
    arrow(300, 260, 336, 260); arrow(576, 260, 612, 260); arrow(852, 260, 888, 260)
    d.line([(1054, 330), (1054, 356), (458, 356), (458, 376)], fill=TEAL, width=4)
    d.polygon([(458, 380), (451, 366), (465, 366)], fill=TEAL)
    arrow(576, 450, 612, 450)
    d.text((64, 580), "Every send is copied to the supervisor; silence is a signal, not a non-event.",
           font=font(20, True), fill=TEXT)
    d.text((64, 622), "Operator = supervisor in this private deployment. Monitoring mock-tested; live deploy + verify is step one.",
           font=font(18), fill=MUTED)
    img.save(DOCS / "architecture.png")
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">',
           '<rect width="1280" height="720" fill="#0b1220"/>',
           '<text x="64" y="66" font-family="sans-serif" font-size="19" font-weight="bold" fill="#2dd4bf">TELEGRAM BOT OPERATIONS</text>',
           '<text x="64" y="116" font-family="sans-serif" font-size="44" font-weight="bold" fill="#f1f5f9">Architecture: watched, not just installed</text>']
    for x0, y0, x1, y1, t, lines, acc in BOXES:
        hexacc = "#%02x%02x%02x" % acc
        svg.append(f'<rect x="{x0}" y="{y0}" width="{x1-x0}" height="{y1-y0}" rx="18" fill="#131e33" stroke="{hexacc}" stroke-width="2"/>')
        svg.append(f'<text x="{x0+26}" y="{y0+42}" font-family="sans-serif" font-size="22" font-weight="bold" fill="#f1f5f9">{t}</text>')
        for i, ln in enumerate(lines):
            svg.append(f'<text x="{x0+26}" y="{y0+82+i*29}" font-family="sans-serif" font-size="19" fill="#94a3b8">{ln}</text>')
    svg.append('<text x="64" y="600" font-family="sans-serif" font-size="20" font-weight="bold" fill="#f1f5f9">Every send is copied to the supervisor; silence is a signal.</text>')
    svg.append('<text x="64" y="640" font-family="sans-serif" font-size="18" fill="#94a3b8">Anonymized case study + tested ops code (mock Telegram API). Monitoring not yet live.</text></svg>')
    (DOCS / "architecture.svg").write_text("\n".join(svg))


def cover():
    img = bg_img(); d = ImageDraw.Draw(img, "RGBA")
    d.text((72, 86), "HEALTH · ESCALATION · BACKUP — ANONYMIZED CASE STUDY", font=font(22, True), fill=TEAL)
    d.text((72, 138), "Telegram Bot Ops", font=font(84, True), fill=TEXT)
    d.text((72, 232), "Watched, Not Just Installed.", font=font(64, True), fill=TEAL)
    d.text((72, 356), "Anonymized case study  ·  health checker  ·  missed-schedule detection", font=font(27), fill=MUTED)
    d.text((72, 398), "Alert escalation  ·  checksum backup/restore  ·  incident playbook", font=font(27), fill=MUTED)
    for i, (big, small) in enumerate([("111/111", "mock API tests"), ("2", "allowlisted users"),
                                      ("1 min", "message checks"), ("8 files", "restore drill")]):
        x = 72 + i * 288
        rr(d, [x, 486, x + 256, 606], 18, PANEL, TEAL, 2)
        center(d, x + 128, 506, big, font(52, True), TEXT)
        center(d, x + 128, 572, small, font(20), MUTED)
    d.text((72, 646), "Private project, not a paying client. Operator = supervisor. Monitoring ready to deploy + live-verify.",
           font=font(18), fill=MUTED)
    img.save(DOCS / "cover.png")


SCENES = [
    ("THE BOT", "A private assistant, two users only", [
        ("Scheduled start message", "local time, every day", TEAL),
        ("Scheduled follow-up", "only if no reply since start", CYAN),
        ("Nightly digest", "plus a copy of every send", TEAL),
        ("Strangers ignored", "allowlist of exactly two", AMBER)]),
    ("MY ROLE, EXACTLY", "Operator = supervisor", [
        ("I run the bot", "and receive every copy + digest", TEAL),
        ("No third person", "no independent oversight claimed", AMBER),
        ("Client shape differs", "supervisor separate from operator", CYAN)]),
    ("EVIDENCE, NOT ASSUMPTIONS", "Silence is a signal", [
        ("Missing copy", "means check now, not later", RED),
        ("Silence follow-up", "never a conclusion about the user", AMBER),
        ("Sent markers persist", "a restart cannot resend", GREEN)]),
    ("MONITORING LAYER", "Health checker + heartbeat", [
        ("Heartbeat freshness", "stale over 180 seconds", TEAL),
        ("Missed / late / duplicate", "15-minute grace window", CYAN),
        ("Telegram getMe + token env", "401 is never retried", AMBER)]),
    ("ALERT ESCALATION", "Dedupe, cooldown, escalate", [
        ("Level 1 alert", "plain text, cannot break formatting", TEAL),
        ("Level 2 at 60 minutes", "level 3 at four hours", AMBER),
        ("Recovery notice", "one message closes the loop", GREEN)]),
    ("BACKUP AND RESTORE", "Checksums, then a real drill", [
        ("SHA-256 manifest", "every file verified", TEAL),
        ("Token never backed up", "token-shaped file aborts backup", RED),
        ("Restore drill executed", "8 files, corruption detected", GREEN)]),
    ("THE PACKAGE", "Honest status, ready to deploy", [
        ("111/111 tests", "unit, integration, failure - mock API", GREEN),
        ("Runbook + playbook", "daily/weekly, restart, rollback", TEAL),
        ("Not a paying client", "monitoring live-verify is step one", AMBER)]),
]
CAPTIONS = [
    "A private Telegram bot sends a morning message, follows up if there is no reply, and reports every night. Two users only. Everyone else is ignored.",
    "I operate it, and I am also the supervisor who receives a copy of every message. That is stated plainly: no third person, no independent oversight.",
    "So the operations have to be evidence based. A missing copy is a signal. Silence is never treated as a conclusion about the user.",
    "This package adds the monitoring layer: a health checker, heartbeat freshness, and missed schedule detection with a grace window.",
    "Alerts are deduplicated, cooled down, and escalated if nobody acts. A recovery notice closes the loop. Plain text, so errors cannot break formatting.",
    "Backups carry checksums for every file. A restore drill on sample data proved recovery, and a corrupted copy was detected.",
    "One hundred eleven tests against a mock Telegram API. Honest status: private project, not a paying client, monitoring ready to deploy and verify live.",
]
VOICE = "en-US-AriaNeural"


def draw_scene(idx, t, dur):
    kicker, title, cards = SCENES[idx]
    img = bg_img(); d = ImageDraw.Draw(img, "RGBA")
    header(d, kicker, title)
    n = len(cards)
    for i, (ctitle, sub, acc) in enumerate(cards):
        start = 0.25 + i * (dur * 0.55 / max(n, 1))
        p = min(max((t - start) / 0.55, 0), 1)
        ease = 1 - (1 - p) ** 3
        if p <= 0:
            continue
        if idx == 0 and n == 4:
            x = 64 + (i % 2) * 592; y = 196 + (i // 2) * 168
            w, h = 560, 140
            shake = math.sin(t * 7 + i * 2) * 3 if p >= 1 else 0
            x += (1 - ease) * -70 + shake
            rr(d, [x, y, x + w, y + h], 18, PANEL, acc, 2)
            d.text((x + 28, y + 24), ctitle, font=font(32, True), fill=TEXT)
            d.text((x + 28, y + 76), sub, font=font(22), fill=MUTED)
            center(d, x + w - 52, y + 38, "!", font(44, True), acc)
        else:
            y = 188 + i * 118; x = 150 + (1 - ease) * -90; w = 980
            rr(d, [x, y, x + w, y + 96], 18, PANEL, acc, 2)
            d.ellipse([x + 26, y + 28, x + 66, y + 68], fill=acc)
            center(d, x + 46, y + 34, "✓" if acc != RED else "×",
                   font(26, True), (11, 18, 32))
            d.text((x + 92, y + 16), ctitle, font=font(29, True), fill=TEXT)
            d.text((x + 92, y + 54), sub, font=font(21), fill=MUTED)
    progress = [0.08, 0.30, 0.48, 0.62, 0.86, 0.94, 1.0][idx]
    local = min(t / max(dur, 0.1), 1)
    pipeline(d, progress * (0.82 + 0.18 * local))
    words = CAPTIONS[idx].split()
    half = len(words) // 2
    shown = " ".join(words[:half]) if local < 0.5 else " ".join(words[half:])
    rr(d, [90, 644, 1190, 712], 12, (0, 0, 0, 190), None)
    wrap_center(d, 640, 652, shown, font(21, True), TEXT, 86, 26)
    return img


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True)
    return float(out.stdout.strip())


def tts_scene(text, out_path):
    # TTS CLI from $TTS_CLI (default: `tts` on PATH), synthetic English voice.
    subprocess.run([os.environ.get("TTS_CLI", "tts"), "speak", "--output", str(out_path),
                    "--language", "en", "--speed", "118", "--text-stdin"],
                   input=text, capture_output=True, text=True,
                   timeout=180, check=True)


def build_video(workdir):
    workdir.mkdir(parents=True, exist_ok=True)
    durations, audios = [], []
    for i, cap in enumerate(CAPTIONS):
        audio = workdir / ("scene%d.mp3" % i)
        tts_scene(cap, audio)
        durations.append(probe_duration(audio) + 0.35)  # breathing room
        audios.append(audio)
    total = sum(durations)
    print("narration total %.1fs" % total)
    # frames
    fps = 24
    frame_dir = workdir / "frames"
    frame_dir.mkdir(exist_ok=True)
    idx = 0
    for si, dur in enumerate(durations):
        for f in range(int(dur * fps)):
            draw_scene(si, f / fps, dur).save(frame_dir / ("%05d.png" % idx))
            idx += 1
    # concat audio with silence padding per scene
    parts = []
    for i, (audio, dur) in enumerate(zip(audios, durations)):
        padded = workdir / ("pad%d.wav" % i)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(audio),
                        "-af", "apad=whole_dur=%.3f" % dur, "-ar", "48000",
                        str(padded)], check=True)
        parts.append(padded)
    concat_list = workdir / "audio.txt"
    concat_list.write_text("".join("file '%s'\n" % p for p in parts))
    voice_wav = workdir / "voice.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(concat_list), "-c", "copy", str(voice_wav)],
                   check=True)
    # loudnorm two-pass to -14 LUFS
    meas = subprocess.run(
        ["ffmpeg", "-i", str(voice_wav), "-af",
         "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True)
    stats = json.loads(meas.stderr[meas.stderr.rindex("{"):meas.stderr.rindex("}") + 1])
    loud = ("loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=%s:measured_TP=%s:"
            "measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true"
            % (stats["input_i"], stats["input_tp"], stats["input_lra"],
               stats["input_thresh"], stats["target_offset"]))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-framerate", str(fps),
         "-i", str(frame_dir / "%05d.png"), "-i", str(voice_wav),
         "-af", loud, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(fps),
         "-c:a", "aac", "-b:a", "160k", "-shortest",
         str(workdir / "demo-raw.mp4")], check=True)
    # Corrective pass: measure integrated loudness and trim gain to -14 LUFS
    # (two-pass loudnorm alone landed at about -15.4 on this voice).
    meas2 = subprocess.run(
        ["ffmpeg", "-i", str(workdir / "demo-raw.mp4"), "-af",
         "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True)
    stats2 = json.loads(meas2.stderr[meas2.stderr.rindex("{"):meas2.stderr.rindex("}") + 1])
    gain = max(-3.0, min(3.0, -14.0 - float(stats2["input_i"]) + 0.65))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(workdir / "demo-raw.mp4"),
         "-c:v", "copy", "-af",
         "loudnorm=I=-14:TP=-1.5:LRA=11,volume=%.2fdB,alimiter=limit=0.84:level=false" % gain,
         "-ar", "48000", "-c:a", "aac", "-b:a", "160k",
         str(DOCS / "demo.mp4")], check=True)
    # SRT
    def ts(s):
        ms = int(round(s * 1000))
        return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms // 60000 % 60,
                                        ms // 1000 % 60, ms % 1000)
    lines, start = [], 0.0
    for i, (cap, dur) in enumerate(zip(CAPTIONS, durations)):
        lines += [str(i + 1), "%s --> %s" % (ts(start), ts(start + dur)), cap, ""]
        start += dur
    (DOCS / "demo.srt").write_text("\n".join(lines))
    vlines, start = ["WEBVTT", ""], 0.0
    for i, (cap, dur) in enumerate(zip(CAPTIONS, durations)):
        vlines += ["%s --> %s" % (ts(start).replace(",", "."),
                                  ts(start + dur).replace(",", ".")), cap, ""]
        start += dur
    (DOCS / "demo.vtt").write_text("\n".join(vlines))
    print("demo.mp4 %.1fs" % probe_duration(DOCS / "demo.mp4"))


if __name__ == "__main__":
    import sys
    diagram(); cover(); print("diagram + cover written")
    if "--video" in sys.argv:
        build_video(pathlib.Path("/tmp/sample-c-demo"))
