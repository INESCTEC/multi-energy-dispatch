# Use a lightweight Python image
FROM python:3.10-slim

# No .pyc files in the image, and logs reach `docker logs` without buffering
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Set working directory inside container
WORKDIR /app

# Ipopt, only needed with SOLVER = "ipopt" in project/config.py. HiGHS, the default solver,
# comes from requirements.txt (the highspy package)
RUN apt-get update && apt-get install -y --no-install-recommends \
    coinor-ipopt \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy the project files into the container (.dockerignore keeps out .env, .git, outputs, ...)
COPY . .

# Run as a non-root user. At runtime the app writes only:
# - the Excel results in project/data_outputs/ (OUTPUT_FOLDER in project/config.py)
# - logs.log in the working directory, /app (project/helper/helper.py)
# - the solver's temporary files in /tmp (writable by every user)
# so those two paths are given to the user; the code stays read-only for it.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p project/data_outputs \
    && touch logs.log \
    && chown -R app:app project/data_outputs logs.log
USER app

# Expose FastAPI port
EXPOSE 8000

# Run FastAPI app (note: app.py is inside services/)
CMD ["uvicorn", "services.app:app", "--host", "0.0.0.0", "--port", "8000"]
