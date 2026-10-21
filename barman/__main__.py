import os
import uvicorn

if __name__ == "__main__":
    uvicorn.run("barman.app:create_app", factory=True, host=os.getenv("BARMAN_HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8787")), access_log=False, workers=1,
                limit_concurrency=24, timeout_keep_alive=5)

