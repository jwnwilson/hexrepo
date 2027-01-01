"""Sends a WAV file to a Whisper server, as the dictation plugin does. Prints what it
heard, then the seconds it took: transcribe.py HOST PORT FILE.wav

Only the standard library, because it also runs inside the Whisper image."""

import json
import socket
import sys
import time
import wave
from io import BufferedReader
from typing import Any

FRAMES_PER_CHUNK = 4096
TIMEOUT_SECONDS = 300


def send(
    connection: socket.socket, kind: str, data: dict[str, Any], payload: bytes = b""
) -> None:
    body = json.dumps(data).encode()
    header = {
        "type": kind,
        "data_length": len(body),
        "payload_length": len(payload),
    }
    connection.sendall(json.dumps(header).encode() + b"\n" + body + payload)


def read_transcript(stream: BufferedReader) -> str:
    while line := stream.readline():
        header = json.loads(line)
        extra = stream.read(header.get("data_length") or 0)
        stream.read(header.get("payload_length") or 0)
        data = (header.get("data") or {}) | (json.loads(extra) if extra else {})
        if header["type"] == "error":
            raise RuntimeError(data.get("text") or "Whisper answered with an error")
        if header["type"] == "transcript":
            return str(data["text"])
    raise RuntimeError("Whisper closed the connection without an answer")


def transcribe(host: str, port: int, path: str) -> tuple[str, float]:
    address = (host, port)
    with (
        wave.open(path, "rb") as recording,
        socket.create_connection(address, TIMEOUT_SECONDS) as connection,
        connection.makefile("rb") as stream,
    ):
        sound = {
            "rate": recording.getframerate(),
            "width": recording.getsampwidth(),
            "channels": recording.getnchannels(),
        }
        send(connection, "transcribe", {"language": "en"})
        send(connection, "audio-start", sound)
        while chunk := recording.readframes(FRAMES_PER_CHUNK):
            send(connection, "audio-chunk", sound, chunk)
        send(connection, "audio-stop", {})
        started = time.monotonic()
        return read_transcript(stream), time.monotonic() - started


if __name__ == "__main__":
    try:
        text, seconds = transcribe(sys.argv[1], int(sys.argv[2]), sys.argv[3])
    except (OSError, RuntimeError) as error:
        sys.exit(f"No transcript: {error}")
    print(text.strip())
    print(f"{seconds:.1f}")
