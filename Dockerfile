FROM python:3.11-slim

# System dependencies: Tesseract + language packs + libmagic
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-ara \
    tesseract-ocr-eng \
    libmagic1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download EasyOCR models at BUILD TIME — not at runtime.
# This prevents the first user from waiting for a 200MB download.
RUN python -c "import easyocr; easyocr.Reader(['ar', 'en'], gpu=False, verbose=False)" \
    && echo "EasyOCR models pre-downloaded successfully"

# Copy source code
COPY . .

# Create required runtime directories
RUN mkdir -p data logs

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

CMD ["python", "-m", "bot.main"]
