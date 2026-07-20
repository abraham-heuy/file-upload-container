from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import Base, engine
from app.routers import files


@asynccontextmanager
async def lifespan(app: FastAPI):
    # For a real deployment, replace this with Alembic migrations.
    # create_all is fine for local dev and for spinning this tool up
    # quickly in a new project.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="file-upload-container",
    description="Reusable file upload/download tool: presigned S3 (or any "
    "S3-compatible provider) transfer, Postgres metadata, pluggable auth.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(files.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
