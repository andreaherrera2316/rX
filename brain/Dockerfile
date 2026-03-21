# ── Stage 1: Build whisper.cpp ───────────────────────────────────────────────
FROM python:3.12-slim AS whisper-build
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 https://github.com/ggerganov/whisper.cpp.git /whisper \
    && cd /whisper \
    && cmake -B build -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON \
    && cmake --build build --config Release -j$(nproc)

# ── Stage 2: Runtime ─────────────────────────────────────────────────────────
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg espeak-ng libsndfile1 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/max

# whisper.cpp binary + tiny model
COPY --from=whisper-build /whisper/build/bin/whisper-cli /opt/max/whisper.cpp/build/bin/whisper-cli
RUN mkdir -p /opt/max/whisper.cpp/models \
    && curl -sL -o /opt/max/whisper.cpp/models/ggml-tiny.bin \
       https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.bin

# Piper TTS
RUN mkdir -p /opt/max/tts/piper \
    && curl -sL https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_x86_64.tar.gz \
       | tar -xz -C /opt/max/tts/piper --strip-components=1

# Voice models: English (Cori) + Spanish (Sharvard)
RUN curl -sL -o /opt/max/tts/en_GB-cori-high.onnx \
       https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/high/en_GB-cori-high.onnx \
    && curl -sL -o /opt/max/tts/en_GB-cori-high.onnx.json \
       https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/high/en_GB-cori-high.onnx.json \
    && curl -sL -o /opt/max/tts/es_ES-sharvard-medium.onnx \
       https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/sharvard/medium/es_ES-sharvard-medium.onnx \
    && curl -sL -o /opt/max/tts/es_ES-sharvard-medium.onnx.json \
       https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/sharvard/medium/es_ES-sharvard-medium.onnx.json

# Python dependencies (install before copying code for layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Brain source code
COPY . /opt/max/brain
WORKDIR /opt/max/brain

# Directories for runtime data
RUN mkdir -p memory/voices memory/recordings

EXPOSE 8080 5001

ENV GEMINI_API_KEY=""
ENV PYTHONUNBUFFERED=1

CMD ["python", "main.py"]
