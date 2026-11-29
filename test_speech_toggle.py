"""Regresi: tombol suara Arona (mute/unmute) di VoiceManager.
Memakai stub untuk sounddevice/recorder/whisper/TTS — tanpa mic, speaker, atau network."""
import sys, types
from unittest import mock

# Stub modul hardware sebelum import VoiceManager.
sd = types.ModuleType("sounddevice"); sd.play = lambda *a, **k: None; sd.wait = lambda: None; sd.stop = mock.Mock()
sys.modules["sounddevice"] = sd
for name, cls in (("speech.recorder", "Recorder"), ("speech.whisper", "SpeechToText")):
    m = types.ModuleType(name); setattr(m, cls, mock.Mock()); sys.modules[name] = m

from speech.voice_manager import VoiceManager, VoiceState  # noqa: E402

def make(enabled=True):
    vm = VoiceManager(companion=mock.Mock(), api_key="x", stt_model_size="tiny", tts_model_name="m", speech_enabled=enabled)
    vm._tts = mock.Mock(); vm._tts.synthesize.return_value = b"\x00\x00" * 10
    vm._player = mock.Mock()
    return vm

results = []
def check(name, ok): results.append((name, ok))

vm = make(True); vm.speak("halo")
check("nyala: TTS + playback jalan", vm._tts.synthesize.called and vm._player.play.called and vm.state == VoiceState.IDLE)

vm = make(False); states = []; vm.set_state_listener(states.append); vm.speak("halo")
check("mati: TTS TIDAK dipanggil (hemat kuota)", not vm._tts.synthesize.called)
check("mati: playback TIDAK jalan", not vm._player.play.called)
check("mati: state kembali IDLE (tidak menggantung)", vm.state == VoiceState.IDLE and VoiceState.SPEAKING not in states)

vm = make(True); vm.set_speech_enabled(False)
check("set False menghentikan playback berjalan", vm._player.stop.called and vm.speech_enabled is False)
vm.set_speech_enabled(True); vm._player.reset_mock(); vm.speak("lagi")
check("dinyalakan lagi: suara kembali", vm._player.play.called and vm.speech_enabled is True)

vm = make(True)
def mute_during_synth(text):
    vm.set_speech_enabled(False); return b"\x00\x00" * 10
vm._tts.synthesize.side_effect = mute_during_synth; vm.speak("halo")
check("mute saat sintesis: hasil tidak diputar", not vm._player.play.called)

vm = make(False); vm._companion.chat.return_value = "balasan"
vm._recorder.stop.return_value = (b"", 16000); vm._stt.transcribe.return_value = "hai"
user, reply = vm.stop_recording_and_respond()
check("alur voice saat mati: teks tetap kembali, state IDLE", (user, reply) == ("hai", "balasan") and vm.state == VoiceState.IDLE and not vm._tts.synthesize.called)

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
print(f"Total: {len(results)} | Failed: {failed}")
raise SystemExit(1 if failed else 0)