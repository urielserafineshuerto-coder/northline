FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE="1"
COPY repo.bundle /tmp/repo.bundle
RUN git clone -b main /tmp/repo.bundle /app && rm /tmp/repo.bundle && git -C /app remote remove origin && chown -R root /app
WORKDIR /app
RUN test "$(git rev-parse HEAD)" = f5f607d04e2b8fb82968a092dc013f05a48d7ccb
RUN ["bash", "-lc", "pip install -e '.[dev,dashboard]'"]
RUN git cat-file -e f5f607d04e2b8fb82968a092dc013f05a48d7ccb
RUN ! git cat-file -e a498941a0b0288e92fe7b79933e5f88dbdb958bb
RUN ! git cat-file -e 3a0aee63d5d4b389a212aba742cfde3e9f28ff26
RUN ! git cat-file -e 82ed7b6c90de6c08533a2749df1d5cd382781c10
RUN ! git cat-file -e db423f19498cbe646165cafac4a95d8903e75819
RUN ! git cat-file -e f7b9352f7a7d376685d1a617315c4e3c6f21275f
