# Prompt / asset log — Telegram Bot Operations

Diagram and cover are built with code (`docs/build_assets.py`, Pillow),
regenerated in this v4 copy on 2026-12-22 after removing internal
version jargon from the header text:
- tool: Python + Pillow, local execution
- prompt / negative prompt / seed / model: NOT APPLICABLE (no generation)
- inputs: box/arrow layout constants in the script; no reference images

The animated `docs/demo.mp4` (synthetic English voice-over, captions in
`demo.srt`/`demo.vtt`, narration text in `docs/demo-script.md`) was
produced in the earlier v3 build. Its exact TTS tool, voice name/ID,
speed, pitch and generation settings were **NOT FOUND** in the source
package and are not reconstructed here; the narration counts in the
video are historical and labeled as such in `docs/demo-script.md`.

| Output | Bytes | SHA-256 |
|---|---:|---|
| docs/architecture.png | 76795 | d134df76526457b39f38e8bb200264f449493ce22a2f6258ccdedf1c6d112b56 |
| docs/architecture.svg | 4440 | 85c5fa56d1ac9512690a570c7fe1b66a3720d5bb63fd812261dc8f00aa0e280c |
| docs/cover.png | 74603 | 31928550562f420d68babd551fdbce68581476ed1700e42833fc226542e6401d |
| docs/demo.mp4 | 2046562 | 3d57f1168285a62bddbe421b8b948a3dd623343f547dce1c4f61d9095300250a |

## Regeneration 2026-12-22 (employer stage-3 audit fix)
- Reason: cover/diagram/demo cited stale 84/84 tests and exact
  start/follow-up clock times; case study named the bot's purpose.
  Fixed source to 111/111, generic scheduled wording, and
  "private two-user assistant bot" (fully anonymized).
- Diagram+cover: `python3 docs/build_assets.py` (Pillow, code-drawn;
  prompt/seed/model NOT APPLICABLE).
- Demo: `TTS_CLI=<platform tts> python3 docs/build_assets.py --video`;
  TTS exact input = 7 CAPTIONS strings in docs/build_assets.py (also
  demo.srt/vtt); tool platform TTS CLI `speak`, language en, speed 118,
  voice default (name/ID NOT RETURNED BY TOOL), pitch NOT RETURNED BY
  TOOL. Video 1280x720 24fps H.264 yuv420p + AAC 160k, -14 LUFS, 65.2 s.
- Outputs: architecture.png 77203 B sha256 b5dfbbaca7b696c68e1d83b5af40281c99adcb6f89a51b39448a031f18f2fccc;
  architecture.svg 4448 B sha256 e0e600293898ba63df566cfd3dda1b24c8f6e5c08057a7fdbaad5e0a1b8e4862;
  cover.png 73946 B sha256 d2f7d76c5c22c0e38925bfc0046bd18109357e1b1add102ff5cffeed361372b1;
  demo.mp4 2089135 B sha256 da0562fa7959febe99f866faeb48b34bbf1adb92576699d032f30a6c22ac0ff7.
