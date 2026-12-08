# kiro in one image: the web page, the voice pipeline, the agent and the SQLite database.
# Run with: docker compose up   (then open http://localhost:8000)
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends curl libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# The denoiser, silence model and turn model (should match turn_model in config.yaml). If a download fails, the image
# still builds: the page and dashboard work, and the page says voice is off because a model file is missing.
ARG TURN_MODEL=base-fp32
RUN mkdir -p models/gtcrn models/indic-smart-turn data \
 && (curl -fsSL -o /tmp/gtcrn.onnx https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/gtcrn_simple.onnx \
     && mv /tmp/gtcrn.onnx models/gtcrn/gtcrn_simple.onnx || echo "could not download GTCRN: voice will be off") \
 && (curl -fsSL -o /tmp/vad.onnx https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx \
     && mv /tmp/vad.onnx models/silero_vad.onnx || echo "could not download the silence model: voice will be off") \
 && (curl -fsSL -o /tmp/turn.onnx https://huggingface.co/adimyth/indic-smart-turn/resolve/main/indic-smart-turn-${TURN_MODEL}.onnx \
     && mv /tmp/turn.onnx models/indic-smart-turn/indic-smart-turn-${TURN_MODEL}.onnx || echo "could not download the turn model: voice will be off")

RUN mkdir -p models/voxlock \
 && for model in voxlock_enroll voxlock_chunk_int8; do \
      (curl -fsSL -o /tmp/${model}.onnx https://github.com/arbazsiddiqui/voxlock/releases/download/sherpa-onnx-models/${model}.onnx \
       && mv /tmp/${model}.onnx models/voxlock/${model}.onnx || echo "could not download ${model}: voice will be off"); \
    done

RUN mkdir -p models/speaker \
 && (curl -fsSL -o /tmp/speaker.onnx https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx \
     && mv /tmp/speaker.onnx models/speaker/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx || echo "could not download CAM++: disable speaker_verification to listen without it")

COPY . .

# The database lives in /app/data (a Docker volume in docker-compose.yml), so it survives restarts.
ENV DATABASE_URL=sqlite:////app/data/kiro.db
EXPOSE 8000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
