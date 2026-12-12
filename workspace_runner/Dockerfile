# SPDX-License-Identifier: Apache-2.0
# Retriva workspace runner image (Spec 053 §7, Phase 3).
#
#   docker build -t retriva-workspace -f workspace_runner/Dockerfile \
#       workspace_runner
#
# Run it with: --user 10001:10001 --cap-drop ALL
#   --security-opt no-new-privileges
#   --security-opt seccomp=workspace_runner/seccomp.json
#   --tmpfs /work:size=400m,uid=10001,gid=10001 --read-only
# on an internal network reachable only from Core.  seccomp.json is
# Docker's default profile plus the five calls nsjail needs to build a
# run's namespaces (make_seccomp.py); the jailed code is filtered again
# by nsjail's own policy (policy.kafel).

ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE} AS nsjail
ARG NSJAIL_TAG=3.4
RUN apt-get update && apt-get install -y --no-install-recommends \
      autoconf bison flex gcc g++ git libprotobuf-dev libnl-route-3-dev \
      make pkg-config protobuf-compiler ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch ${NSJAIL_TAG} \
      https://github.com/google/nsjail.git /src \
 && make -C /src -j4 && strip /src/nsjail

FROM ${PYTHON_IMAGE}
ARG NSJAIL_TAG=3.4
RUN apt-get update && apt-get install -y --no-install-recommends \
      libprotobuf32t64 libnl-route-3-200 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=nsjail /src/nsjail /usr/local/bin/nsjail
COPY requirements-workspace.txt /opt/workspace/
RUN pip install --no-cache-dir -r /opt/workspace/requirements-workspace.txt
COPY policy.kafel runner.py /opt/workspace/
# The runtime digest recorded with every derived file (I-8): Python,
# nsjail and the pinned libraries.
RUN { python3 --version; echo "nsjail ${NSJAIL_TAG}"; \
      cat /opt/workspace/requirements-workspace.txt /opt/workspace/policy.kafel; } \
    | sha256sum | cut -d' ' -f1 > /opt/workspace/RUNTIME_DIGEST \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin workspace \
 && mkdir /work && chown 10001:10001 /work
USER 10001:10001
EXPOSE 8090
CMD ["python3", "-I", "/opt/workspace/runner.py"]
