#!/usr/bin/env python3
"""
Set up free/offline local voice in the dev LocalAI engine: Whisper STT + a
Piper TTS voice, served over LocalAI's OpenAI-compatible /v1/audio/* endpoints.

Why this script exists (the non-obvious parts the gallery install gets wrong):

  1. The localai/localai image has NO `bzip2`, so it can never extract the
     sherpa-onnx Piper voice `.tar.bz2` — the gallery "install" downloads the
     archive but the model directory is never created and TTS 500s. We extract
     the archive on the HOST instead (Python has bz2 built in), into the
     bind-mounted /models dir.
  2. The gallery's auto-generated model config references lexicon/voices/dict
     files that a Piper voice doesn't ship, which crashes the sherpa-onnx
     engine. We write a clean minimal config (onnx + tokens + espeak data).
  3. LocalAI auto-targets the GPU (n_gpu_layers=99999999); on a CPU box the
     `sherpa-onnx` backend crashes. We pin `backend: cpu-sherpa-onnx`.

Idempotent: re-running skips finished downloads and re-asserts the config.

Usage:
    python scripts/setup_local_voice.py            # install + configure
    python scripts/setup_local_voice.py --smoke    # also run a TTS->STT roundtrip

See docs/architecture/LOCAL_VOICE_PROVIDER.md.
"""
import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
import time
import urllib.request

DEFAULT_ENDPOINT = "http://127.0.0.1:18080"
DEFAULT_CONTAINER = "laborforge-dev-localai-1"
DEFAULT_STT_MODEL = "whisper-small"
DEFAULT_TTS_MODEL = "vits-piper-en_US-amy-sherpa"  # downloads vits-piper-en_US-amy-medium voice


def load_roster():
    """The curated multi-voice roster, from modules/voice/piper_voices.py.

    Loaded by file path (not ``import modules.voice``) so this host-run script
    avoids the voice package's heavy optional deps. Falls back to the default
    single voice if the module can't be read.
    """
    import importlib.util

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pv_path = os.path.join(repo_root, "modules", "voice", "piper_voices.py")
    try:
        spec = importlib.util.spec_from_file_location("piper_voices", pv_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return list(mod.RECOMMENDED_ROSTER)
    except Exception as e:  # noqa: BLE001
        print(f"  ! could not load roster ({e}); using single default voice")
        return [DEFAULT_TTS_MODEL]


def _http(method, url, data=None, timeout=30):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    if body:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def installed_models(endpoint):
    try:
        _, raw = _http("GET", f"{endpoint}/v1/models", timeout=10)
        return {m["id"] for m in json.loads(raw).get("data", [])}
    except Exception:
        return set()


def gallery_install(endpoint, model_id):
    """Kick off a gallery download and poll until the files are on disk."""
    print(f"  -> gallery apply {model_id}")
    status, raw = _http("POST", f"{endpoint}/models/apply", {"id": model_id})
    uuid = (json.loads(raw) or {}).get("uuid", "")
    if not uuid:
        print(f"     (no job id; assuming already present)")
        return
    for _ in range(180):
        try:
            _, jraw = _http("GET", f"{endpoint}/models/jobs/{uuid}", timeout=10)
            job = json.loads(jraw)
        except Exception:
            time.sleep(5)
            continue
        if job.get("error"):
            # The bzip2 extract error is EXPECTED for the piper voice — we
            # extract on the host below. Any download itself completed.
            print(f"     job note: {str(job.get('error'))[:120]}")
            return
        if job.get("processed"):
            print("     download complete")
            return
        time.sleep(5)
    print("     (timed out waiting for job; continuing)")


def models_host_path(container):
    out = subprocess.check_output([
        "docker", "inspect", container,
        "--format", '{{range .Mounts}}{{if eq .Destination "/models"}}{{.Source}}{{end}}{{end}}',
    ], text=True).strip()
    if not out:
        raise SystemExit(f"Could not resolve /models bind path for {container}")
    return out


def _archives(models_dir):
    return {f for f in os.listdir(models_dir) if f.endswith(".tar.bz2")}


def extract_archive(models_dir, archive_name):
    """Extract one sherpa Piper voice .tar.bz2 on the host (image lacks bzip2).

    The archive's own top-level dir is the voice dir; extract into /models so it
    lands once. Returns (voice_dir, onnx_filename).
    """
    archive = os.path.join(models_dir, archive_name)
    with tarfile.open(archive, "r:bz2") as t:
        top = t.getnames()[0].split("/", 1)[0]
        t.extractall(models_dir)
    voice_dir = os.path.join(models_dir, top)
    onnx = [f for f in os.listdir(voice_dir) if f.endswith(".onnx")]
    if not onnx:
        raise SystemExit(f"Extracted {archive} but found no .onnx in {voice_dir}")
    print(f"  -> extracted voice to {top}/ ({onnx[0]})")
    return top, onnx[0]


def install_one_voice(endpoint, models_dir, model_id, present):
    """Download + host-extract + configure one Piper voice. Returns True on success.

    Idempotent: an already-served model is skipped; a previously-downloaded but
    unextracted archive is picked up on re-run.
    """
    if model_id in present:
        print(f"  = {model_id} already served")
        return True
    before = _archives(models_dir)
    gallery_install(endpoint, model_id)  # downloads the .tar.bz2 (sherpa voice)
    new = sorted(_archives(models_dir) - before)
    if not new:
        # Archive may already be on disk from a prior partial run — pick any whose
        # extracted voice dir is missing (its config can't exist without it).
        new = [
            a for a in sorted(_archives(models_dir))
            if not os.path.isdir(os.path.join(models_dir, a[: -len(".tar.bz2")]))
        ]
    if not new:
        print(f"  ! {model_id}: no archive downloaded; skipping")
        return False
    ok = False
    for arch in new:
        try:
            voice_dir, onnx = extract_archive(models_dir, arch)
            write_model_config(models_dir, model_id, voice_dir, onnx)
            ok = True
        except SystemExit as e:  # one bad voice shouldn't abort the roster
            print(f"  ! {model_id}: {e}")
    return ok


def write_model_config(models_dir, tts_model, voice_dir, onnx):
    """Clean cpu-sherpa-onnx config — only the files a Piper voice actually ships."""
    cfg = (
        f"backend: cpu-sherpa-onnx\n"
        f"name: {tts_model}\n"
        f"known_usecases:\n  - tts\n"
        f"parameters:\n  model: {voice_dir}/{onnx}\n"
        f"options:\n"
        f"  - tokens:tokens.txt\n"
        f"  - data_dir:espeak-ng-data\n"
        f"  - tts.noise_scale=0.667\n"
        f"  - tts.noise_scale_w=0.8\n"
        f"  - tts.length_scale=1.0\n"
    )
    path = os.path.join(models_dir, f"{tts_model}.yaml")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg)
    print(f"  -> wrote {tts_model}.yaml (cpu-sherpa-onnx)")


def restart_localai(container):
    print("  -> restarting LocalAI to load the new config")
    subprocess.run(["docker", "restart", container], check=True, stdout=subprocess.DEVNULL)
    for _ in range(24):
        try:
            h = subprocess.check_output([
                "docker", "inspect", "--format", "{{.State.Health.Status}}", container
            ], text=True).strip()
        except Exception:
            h = ""
        if h == "healthy":
            print("     healthy")
            return
        time.sleep(5)
    print("     (did not report healthy in time; continuing)")


def smoke(endpoint, tts_model, stt_model):
    print("\n=== smoke: TTS -> STT roundtrip ===")
    phrase = "Local voice is working."
    status, audio = _http("POST", f"{endpoint}/v1/audio/speech",
                          {"model": tts_model, "input": phrase}, timeout=120)
    if status != 200 or len(audio) < 1000:
        raise SystemExit(f"TTS failed (status={status}, bytes={len(audio)}): {audio[:200]!r}")
    print(f"  TTS ok: {len(audio)} bytes")
    # multipart upload for transcription
    boundary = "----lvsmoke"
    parts = []
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{stt_model}\r\n".encode())
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode())
    parts.append(audio)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"{endpoint}/v1/audio/transcriptions", data=b"".join(parts), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    with urllib.request.urlopen(req, timeout=150) as r:
        text = json.loads(r.read()).get("text", "").strip()
    print(f"  STT heard: {text!r}")
    ok = "local voice" in text.lower()
    print(f"  roundtrip: {'PASS' if ok else 'check transcript'}")
    return ok


def main():
    ap = argparse.ArgumentParser(description="Install + configure local voice (Whisper STT + Piper TTS) in LocalAI.")
    ap.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    ap.add_argument("--container", default=DEFAULT_CONTAINER)
    ap.add_argument("--tts-model", default=os.environ.get("LF_LOCAL_MODELS_AUDIO_TTS_MODEL", DEFAULT_TTS_MODEL))
    ap.add_argument("--stt-model", default=os.environ.get("LF_LOCAL_MODELS_AUDIO_STT_MODEL", DEFAULT_STT_MODEL))
    ap.add_argument("--roster", action="store_true",
                    help="install the full curated multi-voice roster (distinct "
                         "per-agent voices), not just --tts-model")
    ap.add_argument("--smoke", action="store_true", help="run a TTS->STT roundtrip after setup")
    args = ap.parse_args()

    voices = load_roster() if args.roster else [args.tts_model]
    # The smoke/default voice must be in the set so the roundtrip has a voice.
    if args.tts_model not in voices:
        voices = [args.tts_model] + voices

    print(f"LocalAI: {args.endpoint}  container: {args.container}")
    print(f"Voices to install ({len(voices)}): {', '.join(voices)}")
    present = installed_models(args.endpoint)

    print("\n[1/4] Whisper STT")
    if args.stt_model in present:
        print(f"  = {args.stt_model} already served")
    else:
        gallery_install(args.endpoint, args.stt_model)

    print("\n[2/4] Piper TTS download")
    print("\n[3/4] extract + configure Piper voices (host-side; image has no bzip2)")
    models_dir = models_host_path(args.container)
    print(f"  /models -> {models_dir}")
    installed_ok, failed = [], []
    for model_id in voices:
        if install_one_voice(args.endpoint, models_dir, model_id, present):
            installed_ok.append(model_id)
        else:
            failed.append(model_id)

    print("\n[4/4] reload")
    restart_localai(args.container)

    # Report what actually serves (LocalAI is the source of truth).
    now_served = installed_models(args.endpoint)
    served = [v for v in voices if v in now_served]
    print(f"\nServed Piper voices ({len(served)}/{len(voices)}): {', '.join(served) or 'none'}")
    if failed:
        print(f"  ! not configured: {', '.join(failed)}")

    if args.smoke:
        ok = smoke(args.endpoint, args.tts_model, args.stt_model)
        sys.exit(0 if ok else 1)
    print("\nDone. Local voice models served at", f"{args.endpoint}/v1/audio/*")


if __name__ == "__main__":
    main()
