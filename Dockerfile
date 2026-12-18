FROM python:3.12-slim
ARG WITH_AI=0
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-ai.txt .
RUN if [ "$WITH_AI" = 1 ]; then pip install --no-cache-dir -r requirements-ai.txt; fi
COPY app.py .
COPY web/ web/
RUN useradd --uid 10001 --create-home clipper
USER 10001
ENV CLIPPER_BIND=0.0.0.0 PORT=8765
EXPOSE 8765
CMD ["python", "app.py"]
