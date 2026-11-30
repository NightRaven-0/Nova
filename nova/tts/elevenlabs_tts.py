# tts/elevenlabs_tts.py
# Speaking (text → ElevenLabs voice) using the new SDK

from elevenlabs.client import ElevenLabs
from elevenlabs.play import play
from nova.config import ELEVENLABS_API_KEY, VOICE_ID, LOCAL_ONLY_MODE

client = ElevenLabs(api_key=ELEVENLABS_API_KEY)

def speak(text: str) -> None:
    """Convert text to speech using ElevenLabs."""
    if LOCAL_ONLY_MODE:
        print(f"[LOCAL_TTS_DISABLED] {text}")
        return

    text = text.strip()
    if not text:
        return

    try:
        audio = client.text_to_speech.convert(
            text=text,
            voice_id=VOICE_ID,
            model_id="eleven_multilingual_v2",
            output_format="mp3_44100_128",
        )
        play(audio)
    except Exception as e:
        print(f"[TTS error] {e}")
