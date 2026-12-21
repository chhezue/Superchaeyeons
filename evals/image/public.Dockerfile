FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
RUN pip install --no-cache-dir pytest==8.4.1 pytest-asyncio==1.5.0 pyyaml==6.0.5 attrs==26.1.0 urllib3==1.26.20 idna==2.10 chardet==3.0.4 certifi==2026.11.20 pytest-httpbin==2.1.0 pytest-mock==3.17.0 pysocks==1.7.1
