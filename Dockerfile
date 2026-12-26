# syntax=docker/dockerfile:1
FROM python:3.15.3-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=10000
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check
COPY bot.py gunicorn.conf.py ./
COPY core/ core/
COPY features/ features/
COPY ui/ ui/
COPY your_application/ your_application/
USER 65532:65532
CMD ["gunicorn", "bot:app"]
