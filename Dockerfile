FROM python:3.11-slim

# 使用国内 Debian 镜像源（腾讯云）
RUN sed -i 's|deb.debian.org|mirrors.tencent.com|g' /etc/apt/sources.list.d/debian.sources 2>/dev/null || \
    sed -i 's|deb.debian.org|mirrors.tencent.com|g' /etc/apt/sources.list 2>/dev/null || true

# 系统依赖：LibreOffice（截图）、poppler（PDF转PNG）、中文字体、Redis、编译工具
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-impress \
    poppler-utils \
    fonts-wqy-microhei \
    fonts-wqy-zenhei \
    fonts-noto-cjk \
    libxml2-dev \
    libxslt1-dev \
    gcc \
    redis-server \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先装依赖（利用 Docker 缓存层）
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt

# 复制项目文件
COPY . .

# 创建输出和数据目录
RUN mkdir -p /app/output /app/data

# 启动脚本：同时启动 Redis + Celery Worker + Uvicorn
COPY <<'EOF' /app/start.sh
#!/bin/bash
set -e

# 启动 Redis
redis-server --daemonize yes --bind 127.0.0.1

# 启动 Celery Worker（后台）
celery -A server.services.celery_tasks worker --loglevel=info --concurrency=2 &
CELERY_PID=$!

# 启动 Uvicorn（前台）
uvicorn server.app:app --host 0.0.0.0 --port 8000
EOF

RUN chmod +x /app/start.sh

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
ENV REDIS_URL=redis://localhost:6379/0
ENV DATABASE_URL=sqlite:///./data/resume_agent.db

EXPOSE 8000

CMD ["/app/start.sh"]
