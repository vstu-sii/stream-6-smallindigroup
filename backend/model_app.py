"""Standalone model API: python -m uvicorn backend.model_app:app."""

from fastapi import FastAPI
from backend.routers.ai import router

app = FastAPI(title="Reviews Analyzer — baseline model API", version="0.3.0")
app.include_router(router)


# Expose the authored contract in Swagger instead of a body-less Request signature.
def openapi():
    import copy
    from backend.routers.ai import SPEC

    schema = copy.deepcopy(SPEC)
    schema["info"]["version"] = "0.3.0-baseline"
    schema["info"]["description"] = (
        "Implemented experimental baseline; product quality gates are not passed."
    )
    schema["servers"] = [{"url": "/"}]
    schema["components"]["schemas"]["ReviewInput"]["properties"]["text"][
        "maxLength"
    ] = 4000
    return schema


app.openapi = openapi
