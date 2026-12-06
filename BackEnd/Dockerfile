FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/var/cache/huggingface
WORKDIR /srv/BackEnd
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements-runtime.txt .
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 && \
    pip install -r requirements-runtime.txt && \
    pip install https://github.com/explosion/spacy-models/releases/download/en_core_web_lg-3.8.0/en_core_web_lg-3.8.0-py3-none-any.whl && pip check
RUN useradd --create-home --uid 10001 handover && \
    mkdir -p /srv/chroma_data /var/cache/huggingface && \
    chown handover:handover /srv/chroma_data /var/cache/huggingface
COPY app ./app
USER handover
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
