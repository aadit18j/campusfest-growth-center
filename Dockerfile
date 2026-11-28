# Works on Hugging Face Spaces (Docker SDK, runs as user 1000), Render, Railway and any Docker host.
FROM python:3.11-slim
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR $HOME/app
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt
COPY --chown=user . .
ENV HOST=0.0.0.0 PORT=7860 NO_BROWSER=1
EXPOSE 7860
CMD ["python", "run.py"]
