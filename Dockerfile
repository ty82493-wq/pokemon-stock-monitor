FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends nginx && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py monitor.py msrp.py push_app.py pokemon_center.py proxy.conf start.sh ./
COPY web ./web
EXPOSE 8080
CMD ["bash", "start.sh"]
