ARG BASE=debian:bookworm-slim
FROM ${BASE} AS common
ARG MIRROR=http://deb.debian.org/debian
RUN rm -f /etc/apt/sources.list.d/* && echo "deb $MIRROR bookworm main" > /etc/apt/sources.list && echo "deb ${MIRROR}-security bookworm-security main" >> /etc/apt/sources.list && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y python3-flask python3-waitress python3-usb libusb-1.0-0
ENV LANG=C.UTF-8 HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
FROM common AS renderer
RUN DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends gunicorn python3-fitz python3-pil libheif-examples libreoffice-writer libreoffice-impress libreoffice-calc fonts-noto-cjk fonts-crosextra-carlito fonts-liberation2 && rm -rf /var/lib/apt/lists/*
COPY src/ /app/
USER 10001:10001
CMD ["gunicorn","-w","4","-t","150","-b","unix:/ipc/render.sock","dongting.renderer:app"]
FROM common AS gateway
RUN DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-qrcode python3-pil && rm -rf /var/lib/apt/lists/*
COPY src/ /app/
USER 10001:10001
CMD ["python3","-m","dongting.gateway"]
