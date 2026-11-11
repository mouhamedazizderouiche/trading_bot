FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HOME=/home/app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN groupadd --system --gid 10001 app && \
    useradd --system \
    --uid 10001 \
    --gid app \
    --home-dir /home/app \
    --create-home \
    --shell /usr/sbin/nologin \
    app

COPY --chown=app:app . .

USER 10001:10001

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]