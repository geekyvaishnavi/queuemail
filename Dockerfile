FROM python:3.13-slim

WORKDIR /app

# Copy requirements first so this layer is cached unless deps change.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Default; each compose service overrides this with its own command.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
