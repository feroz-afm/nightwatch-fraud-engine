"""Start the service on $PORT (works on hosts that do not expand shell variables in the start command)."""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), workers=1)
