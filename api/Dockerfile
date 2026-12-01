FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HOME=/home/genomeai
ENV GENOMEAI_JOB_TEMP_DIR=/tmp/genomeai-jobs

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --home-dir /home/genomeai --shell /usr/sbin/nologin genomeai \
    && mkdir -p /data /home/genomeai/.vep /tmp/genomeai-jobs \
    && chown -R genomeai:genomeai /home/genomeai /tmp/genomeai-jobs

COPY api ./api
COPY scripts ./scripts
COPY schemas ./schemas
COPY Data/gene_panel.txt ./Data/gene_panel.txt
USER genomeai

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
