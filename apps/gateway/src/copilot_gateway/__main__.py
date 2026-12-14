import os

import uvicorn

from copilot_gateway.app import create_app

uvicorn.run(
    create_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8080"))
)
