# Reference data: planet positions (NASA JPL) and places (GeoNames). Its own stage, so it's cached between builds.
FROM python:3.14-slim AS reference
WORKDIR /reference
ADD --checksum=sha256:a20a7139da04cbc462454634918e9a9ca69127044e2cc9d4f9c16e238d2deedc \
    https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp de421.bsp
ADD https://download.geonames.org/export/dump/cities5000.zip \
    https://download.geonames.org/export/dump/admin1CodesASCII.txt \
    https://download.geonames.org/export/dump/countryInfo.txt geodata/
RUN cd geodata && python -m zipfile -e cities5000.zip . && rm cities5000.zip && chmod -R a+rX /reference


FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/app/data

WORKDIR /app

COPY requirements.docker.txt .
RUN pip install -r requirements.docker.txt

COPY --from=reference /reference reference/

# Run as a non-root user that can write only to the data folder (the database volume).
RUN useradd --create-home --uid 10001 appuser && mkdir data && chown appuser data

COPY app.py .
COPY celeste/ celeste/

USER appuser
VOLUME /app/data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# The OpenAI key comes from the environment at run time (docker run --env-file), never from the image.
# One process only: live chat connections are kept in memory.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
