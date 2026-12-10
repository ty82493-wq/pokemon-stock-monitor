FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py monitor.py msrp.py start.sh ./
EXPOSE 8080
CMD ["bash", "start.sh"]
