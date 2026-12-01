FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git chromium chromium-sandbox xvfb x11vnc gosu tini fonts-liberation fonts-noto-cjk ca-certificates && rm -rf /var/lib/apt/lists/*
RUN dpkg-query -W chromium-sandbox && test -u /usr/lib/chromium/chrome-sandbox && stat -c '%U %G %a %n' /usr/lib/chromium/chrome-sandbox
RUN useradd --system --create-home --shell /bin/sh hitel
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY runtime/patch_vendor.py runtime/stream_capture.py runtime/dom_reader.py runtime/startup_dom.py /tmp/
ARG UPSTREAM_COMMIT=497527dceabfa3f95961e23c291e618c5570f1ac
RUN git clone --no-checkout https://github.com/Octo-Lex/ChatGPT-Web2API.git /tmp/vendor && git -C /tmp/vendor checkout --detach "$UPSTREAM_COMMIT" && test "$(git -C /tmp/vendor rev-parse HEAD)" = "$UPSTREAM_COMMIT" && python /tmp/patch_vendor.py /tmp/vendor && pip install --no-cache-dir /tmp/vendor && rm -rf /tmp/vendor
COPY server ./server
COPY runtime ./runtime
RUN sed -i 's/\r$//' /app/runtime/*.sh && chmod 755 /app/runtime/*.sh && test -s /app/runtime/entrypoint.sh && /bin/sh -n /app/runtime/entrypoint.sh
EXPOSE 8080
ENTRYPOINT ["/usr/bin/tini","-s","--","/app/runtime/entrypoint.sh"]
