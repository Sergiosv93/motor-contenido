# Voces de referencia (voice cloning)

El módulo de audio (Qwen3-TTS) necesita un audio de referencia por género para
clonar la voz que narrará el video. Coloca aquí:

```
voices/
├── female_es.wav   # 10-20s de habla limpia, de dominio público
├── female_es.txt   # transcripción EXACTA de lo que se escucha en el WAV
├── male_es.wav
└── male_es.txt
```

Los nombres de archivo son configurables en `config/settings_audio.json`
(`voice_female_file`, `voice_male_file`, `voice_samples_path`) -- no están
hardcodeados en el código.

## Requisitos del audio

- 10-20 segundos de habla limpia, sin música ni ruido de fondo.
- Debe ser de dominio público o de una fuente sobre la que tengas derechos de uso
  (ej. grabación propia, LibriVox, Common Voice).
- El `.txt` debe contener EXACTAMENTE lo que se dice en el audio -- si el audio
  dura 15s, la transcripción debe ser de ~15s de texto leído, no un poema completo.

## Qué voz se usa

`config/settings_audio.json` define el género por defecto (`voice.gender`,
`"male"` o `"female"`) y no cambia por request -- si quieres alternar de voz
entre videos, edita ese archivo (se relee en cada petición, no hace falta
reiniciar el motor).
