FROM python:3.12-slim
WORKDIR /app

# CPU-only PyTorch: the default Linux wheel pulls in GBs of CUDA libraries.
# Pinned here because requirements.txt would install the default one.
RUN pip install --no-cache-dir torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Run as a normal user, who can write to the database folder but can't change the code
RUN useradd --create-home app && mkdir db && chown app db
COPY . .
USER app

# Build the vector DB and cache the embedding model inside the image
RUN python ingest.py

# The model is cached now, so don't hit the network at runtime
ENV HF_HUB_OFFLINE=1

EXPOSE 8000
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
