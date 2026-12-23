from fastapi import FastAPI

app = FastAPI(
    title="DeployFlow",
    description="Automated Application Deployment Platform",
    version="1.0.0"
)

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "DeployFlow Backend",
        "version": "1.0.0",
        "environment": "development"
    }