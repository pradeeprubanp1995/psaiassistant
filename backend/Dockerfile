FROM python:3.12-slim
WORKDIR /code
ENV PYTHONPATH=/code
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
