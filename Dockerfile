# A small Linux with the same Python version as the tests.
FROM python:3.11-slim

WORKDIR /wijha

# Dependencies first: Docker reuses this slow step until pyproject.toml changes.
# "." installs what the app needs to run, without the dev group (pytest).
COPY pyproject.toml .
RUN python -m pip install --no-cache-dir .

COPY app ./app

# Run as an ordinary user, who can read the code but not change it.
RUN useradd --system wijha
USER wijha

EXPOSE 8000

# 0.0.0.0 accepts requests from outside the container. 127.0.0.1 would not.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
