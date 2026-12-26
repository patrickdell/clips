FROM mcr.microsoft.com/playwright/python:v1.66.1-noble
RUN apt-get update -qq && apt-get install -y -qq xdotool xvfb openbox >/dev/null
WORKDIR /srv
COPY requirements.txt requirements-test.txt ./
RUN pip install -q --break-system-packages --ignore-installed -r requirements.txt pytest==9.2.0 playwright==1.66.1
COPY interests.md .
COPY app ./app
COPY extension ./extension
COPY e2e ./e2e
CMD ["bash", "-c", "xvfb-run -a -s '-screen 0 1280x900x24' bash -c 'openbox & exec python3 -m pytest -q -p no:cacheprovider --tb=short e2e/'\"$TEST\""]
