FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Run as a normal user, who can write to the database folder but can't change the code
RUN useradd --create-home app && mkdir db model && chown app db model
COPY . .
USER app

# Build the vector DB and cache the embedding model inside the image. The model is kept
# here, not in the home folder: AWS Lambda runs the app as another user, who can't open that.
ENV HF_HOME=/app/model
RUN python ingest.py

# The model is cached now, so don't hit the network at runtime
ENV HF_HUB_OFFLINE=1

# Lets AWS Lambda run this ordinary web server, and stream its answers. Lambda starts
# everything in /opt/extensions; anywhere else it's ignored.
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter
ENV AWS_LWA_PORT=8000 AWS_LWA_READINESS_CHECK_PATH=/health AWS_LWA_INVOKE_MODE=response_stream

EXPOSE 8000
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
