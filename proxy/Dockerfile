# proxy/Dockerfile
FROM python:3.12-alpine
# openssh-client is only used when SSH_HOST is set, stunnel when TLS_HOST is set (optional tunnels to the SOCKS server)
RUN apk add --no-cache openssh-client stunnel
COPY config.py relay.py pipe.py route.py names.py state.py stats.py sysinfo.py version.py diskq.py socks5.py tunnel.py tunnel_tls.py page.html /
RUN mkdir /q && chown nobody /q
ENV QDIR=/q
# set by the release build (YYYYMMDD.X); a local build leaves it empty and version.py says "dev"
ARG KODI_HILFER_VERSION=
ENV KODI_HILFER_VERSION=$KODI_HILFER_VERSION
VOLUME /q
USER nobody
EXPOSE 3128
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s CMD ["python", "-c", "import os, socket, urllib.request as u; p = int(os.environ.get('PORT', '3128')); on = os.environ.get('STATS', '1').strip().lower() in ('1', 'true', 'yes', 'on'); u.urlopen(f'http://127.0.0.1:{p}/stats.json', timeout=4).read() if on else socket.create_connection(('127.0.0.1', p), 4).close()"]
CMD ["python", "-u", "/relay.py"]
