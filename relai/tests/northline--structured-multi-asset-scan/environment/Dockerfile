FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE="1"
COPY repo.bundle /tmp/repo.bundle
RUN git clone -b main /tmp/repo.bundle /app && rm /tmp/repo.bundle && git -C /app remote remove origin && chown -R root /app
WORKDIR /app
RUN test "$(git rev-parse HEAD)" = a498941a0b0288e92fe7b79933e5f88dbdb958bb
RUN ["bash", "-lc", "pip install -e '.[dev,dashboard]'"]
RUN git cat-file -e a498941a0b0288e92fe7b79933e5f88dbdb958bb
RUN ! git cat-file -e 0a87848ab10a224b71842bbd14c9fda04a00847e
RUN ! git cat-file -e bdf664e1ea96cfac88ab3b7cdf82aed0c80d4c65
RUN ! git cat-file -e fbb46fa857ba4c24c66571a5602dce7348836141
RUN ! git cat-file -e 16fe039854e4bb5e4898928a1d3116e7fbd6f9b1
RUN ! git cat-file -e 6ad43189a2307cd7fbe5d01d3df01bfd3938a01a
RUN ! git cat-file -e e6690864292b8fb06c5eee80b20c775204f5758e
RUN ! git cat-file -e b2b2b6f295bb0f90bb180b047400e750c0b9dc18
RUN ! git cat-file -e 5672da910650d30fb8a944c8ea7b8ba7fb2dc3a9
RUN ! git cat-file -e 065a3080d13f98d9023a2909558b14164f004b6a
RUN ! git cat-file -e 41416bfdd0502942b714236638c649e93f54162c
RUN ! git cat-file -e 118ed6098345e55d4f904dc20043283b5e338dba
RUN ! git cat-file -e 635d5409d1c70dbf805a5e1568d0ecb0e8f2ff35
RUN ! git cat-file -e 92c9fb66e14f38e720fd2578dc3dbe5686b4ab5c
RUN ! git cat-file -e 0b7c985056b41472ccd3a63bf4511409cfc6c772
RUN ! git cat-file -e d38040f4ae2efa2c14df23903a7831137f8ad2a5
RUN ! git cat-file -e 8a00fc3b28ee21e6029b80292cb63281a0766d70
RUN ! git cat-file -e 55fe09cfe5dca8188ebb0061489a6e9ce220430f
RUN ! git cat-file -e a9eb92bb3114e0ad82cb68a9f9d8634732b06419
RUN ! git cat-file -e 109bae2ee06f0f54bf62281797d9d8f38d38f5f3
RUN ! git cat-file -e 3e46527158e91f810cc17e1c5c87c8a0444e7318
RUN ! git cat-file -e 1bd619ac532bd7a0a3ad191b5fc42688ecdaaa4a
RUN ! git cat-file -e 9d4ccc5f0bd7e7fcf7b4f094ef0b67e3491b9015
RUN ! git cat-file -e 1776e6ee824a54f1247ae580c22b837e3633d045
