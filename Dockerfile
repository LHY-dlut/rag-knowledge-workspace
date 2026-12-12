FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock /app/
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
RUN useradd --create-home rag \
    && install -d -o rag -g rag /app/data /app/data/uploads

COPY pyproject.toml /app/
COPY app /app/app
ARG INSTALL_OCR=false
RUN pip install --no-cache-dir --no-deps . \
    && if [ "$INSTALL_OCR" = "true" ]; then pip install --no-cache-dir ".[ocr]"; fi

USER rag
RUN test -w /app/data && test -w /app/data/uploads && test ! -w /app/app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
