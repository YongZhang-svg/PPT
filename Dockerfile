# ─────────────────────────────────────────────────────────────
# OpenHarness Agent Image
# Based on: python:3.14-slim
# Purpose: PPT-Master agent with openharness-ai runtime
# ─────────────────────────────────────────────────────────────

FROM python:3.14-slim


# ── System Dependencies ─────────────────────────────────────
# Required for compiling Python packages (numpy, pillow, etc.)
# and PPT-related libraries (PyMuPDF, reportlab, svglib)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    pkg-config \
    tini \
    libcairo2-dev \
    libffi-dev \
    libxml2-dev \
    libxslt1-dev \
    zlib1g-dev \
    libjpeg-dev \
    libpng-dev \
    libfreetype6-dev \
    liblcms2-dev \
    libopenjp2-7-dev \
    libtiff5-dev \
    libwebp-dev \
    libharfbuzz-dev \
    libfribidi-dev \
    libmagic1 \
    curl \
    ca-certificates \
    locales \
    && rm -rf /var/lib/apt/lists/* \
    && locale-gen zh_CN.UTF-8 en_US.UTF-8

# ── Node.js (required by oh TUI frontend) ───────────────────
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*


ENV LANG=zh_CN.UTF-8 \
    LC_ALL=zh_CN.UTF-8 \
    LANGUAGE=zh_CN:zh

WORKDIR /app

# ── Install Python Dependencies ─────────────────────────────
COPY requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

# ── Pre-install oh TUI frontend (npm install at build time) ───
# Run oh once to trigger npm install, so it's baked into the image
# and no internet access needed at runtime (air-gapped / intranet)
RUN oh

# ── Application Setup ───────────────────────────────────────
# Create .openharness mount point (will be overridden by volume mount)
COPY ./.openharness /root/.openharness

# Copy backend code
COPY ./backend /app/backend

# Create projects directory
RUN mkdir -p /app/projects /app/data /app/uploads

# ── Runtime Configuration ───────────────────────────────────
# Default port for FastAPI server
EXPOSE 8000

# FastAPI entry point，使用 tini 作为 init 进程收割僵尸
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
