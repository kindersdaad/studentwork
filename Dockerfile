FROM python:3.11-slim

WORKDIR /app

# 安装中文字体，保证 matplotlib 图表中的中文正常显示
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONIOENCODING=utf-8

CMD ["python", "run_all.py"]
