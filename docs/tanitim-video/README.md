# Agent Platform — Reklam ve Tanıtım Videoları

Bu dizin, `katalog/katalog.html` içeriğinden üretilen **16:9 yatay tanıtım** ve **9:16 dikey sosyal medya reklam** videolarını ve tüm kaynak dosyalarını içerir.

## Çıktılar
- `Agent_Platform_Tanitim_16x9.mp4` — 1920×1080, 30 FPS, 35.8 sn (YouTube / Sunum / LinkedIn)
- `Agent_Platform_Reklam_9x16.mp4` — 1080×1920, 30 FPS, 35.8 sn (Instagram Reels / Shorts / TikTok)

## Kaynak Dosyalar
- `promo_16x9.html` / `promo_9x16.html` — Hareketli sahne şablonları (metin/zamanlama değişikliği buradan yapılır)
- `render_video.py` — Google Chrome (CDP) + FFmpeg ile deterministik 30 FPS render aracı
- `audio/` — Türkçe dış ses parçaları (`vo_1.wav`–`vo_7.wav`), fon müziği (`bgm.m4a`) ve mikslenmiş ana ses (`master_audio.wav`)
- `img/` — Katalog arayüz ekran görüntüleri

## Yeniden Render Etmek İçin
```bash
# 16:9 yatay video
uv run --with websockets python3 render_video.py \
  --root-dir . --html promo_16x9.html \
  --width 1920 --height 1080 --fps 30 --duration 35.80 \
  --audio audio/master_audio.wav \
  --output Agent_Platform_Tanitim_16x9.mp4

# 9:16 dikey video
uv run --with websockets python3 render_video.py \
  --root-dir . --html promo_9x16.html \
  --width 1080 --height 1920 --fps 30 --duration 35.80 \
  --audio audio/master_audio.wav \
  --output Agent_Platform_Reklam_9x16.mp4
```
