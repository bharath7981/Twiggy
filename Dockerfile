FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 -m genie && mkdir /state && chown genie /state
COPY . .
USER genie
ENV DB=/state/twiggy.db PYTHONDONTWRITEBYTECODE=1 PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
