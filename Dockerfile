# Save YouTube videos straight into your own S3 bucket, R2, B2, Spaces or MinIO. No disk, no FFmpeg.
FROM python:3.13-alpine

COPY pyproject.toml README.md LICENSE youtube_to_s3.py /src/
RUN pip install --no-cache-dir /src && rm -r /src && adduser -D user && mkdir /work && chown user /work

USER user
WORKDIR /work
ENTRYPOINT ["youtube-to-s3"]
CMD ["--help"]
