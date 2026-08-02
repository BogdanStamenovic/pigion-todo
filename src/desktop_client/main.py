import argparse
import sys
import uuid
from pathlib import Path

import pyttsx3
import requests
from faster_whisper import WhisperModel

from .audio import record_until_silence
from .config import ClientConfig

EXIT_WORDS = {"exit", "quit", "stop", "goodbye", "cancel"}


def send_request(config: ClientConfig, text: str, session_id: str) -> str:
    response = requests.post(
        f"{config.server_url.rstrip('/')}/api/v1/voice",
        headers={"X-Pigion-Key": config.api_key},
        json={"text": text, "session_id": session_id, "client": "desktop"},
        timeout=90,
    )
    response.raise_for_status()
    return str(response.json()["response"])


def transcribe(model: WhisperModel, audio: object, language: str | None) -> str:
    segments, _ = model.transcribe(
        audio,
        language=language,
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Talk to the Pigion todo assistant")
    parser.add_argument("--config", type=Path, help="Path to desktop JSON config")
    parser.add_argument(
        "--text", action="store_true", help="Use typed input instead of microphone/STT"
    )
    parser.add_argument(
        "--no-tts", action="store_true", help="Print responses without speaking them"
    )
    args = parser.parse_args()

    try:
        config = ClientConfig.load(args.config)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

    speaker = None if args.no_tts else pyttsx3.init()
    model = (
        None if args.text else WhisperModel(config.whisper_model, device="cpu", compute_type="int8")
    )
    session_id = f"desktop-{uuid.uuid4()}"

    greeting = "Pigion is ready. What would you like to do?"
    print(greeting)
    if speaker:
        speaker.say(greeting)
        speaker.runAndWait()

    while True:
        try:
            if args.text:
                utterance = input("You: ").strip()
            else:
                print("Listening…", flush=True)
                audio = record_until_silence(
                    config.silence_seconds,
                    config.silence_threshold,
                    config.max_record_seconds,
                    on_started=lambda: print("Speech detected…", flush=True),
                )
                utterance = transcribe(model, audio, config.language)  # type: ignore[arg-type]
                print(f"You: {utterance}")
            if not utterance:
                continue
            if utterance.casefold().strip(" .!?") in EXIT_WORDS:
                break
            answer = send_request(config, utterance, session_id)
            print(f"Pigion: {answer}")
            if speaker:
                speaker.say(answer)
                speaker.runAndWait()
        except KeyboardInterrupt:
            break
        except requests.RequestException as exc:
            print(f"Server error: {exc}", file=sys.stderr)
            if speaker:
                speaker.say("I could not reach the server. Please try again.")
                speaker.runAndWait()
    print("Goodbye.")


if __name__ == "__main__":
    main()
