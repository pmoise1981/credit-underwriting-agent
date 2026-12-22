FROM public.ecr.aws/docker/library/python:3.12-slim

# Lets an ordinary web server run on Lambda; does nothing anywhere else
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.9.1 /lambda-adapter /opt/extensions/lambda-adapter

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY multi_agent multi_agent
RUN python -m compileall -q multi_agent

# AWS_LWA_ASYNC_INIT: startup may take longer than Lambda's 10-second init limit
ENV API_HOST=0.0.0.0 API_PORT=8080 AWS_LWA_PORT=8080 AWS_LWA_ASYNC_INIT=true PYTHONUNBUFFERED=1
CMD ["python", "-m", "multi_agent.api", "--with-mcp-server"]
