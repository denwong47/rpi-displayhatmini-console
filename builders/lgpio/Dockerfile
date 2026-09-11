FROM python:3.13-slim AS BASE

RUN apt update && apt install -y swig wget unzip build-essential
RUN pip install --upgrade pip setuptools

COPY ./build.sh /root/build.sh
RUN chmod +x /root/build.sh

WORKDIR /root

ENTRYPOINT ["/root/build.sh"]
