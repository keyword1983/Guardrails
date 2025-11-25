# NeMo Guardrails 獨立服務器 Docker 鏡像

FROM python:3.10-slim

# 設置工作目錄
WORKDIR /app

# 安裝系統依賴（NeMo Guardrails 需要）
RUN apt-get update && apt-get install -y \
  build-essential \
  && rm -rf /var/lib/apt/lists/*

# 複製依賴文件並安裝 Python 包
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 複製應用程序代碼
COPY guardrails_server.py .
COPY configs/ ./configs/

# 創建非 root 用戶
RUN useradd --create-home --shell /bin/bash app \
  && chown -R app:app /app
USER app

# 暴露端口
EXPOSE 8000

# 設置環境變量
ENV GUARDRAILS_CONFIG_PATH=/app/configs
ENV PYTHONPATH=/app

# 健康檢查
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:8000/health || exit 1

# 啟動命令
CMD ["python", "guardrails_server.py", "--host", "0.0.0.0", "--port", "8000"]
