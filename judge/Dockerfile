FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends g++ && rm -rf /var/lib/apt/lists/*
# judge code: root-owned, not writable by the runtime user
COPY judge/verdict_judge /opt/verdict/verdict_judge
RUN chmod -R go-w /opt/verdict && python -m compileall -q /opt/verdict
RUN useradd -u 10001 -M -s /usr/sbin/nologin judge
USER 10001:10001
WORKDIR /opt/verdict
ENV PYTHONPATH=/opt/verdict PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python", "-m", "verdict_judge.worker"]
