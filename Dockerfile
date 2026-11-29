FROM python:3.11-slim
WORKDIR /w
COPY . /w
# The bundle entrypoint runs the offline self-test (frozen anchors), so no
# network, no PDF and no extra packages are needed.
CMD ["python", "src/reproduce.py"]
